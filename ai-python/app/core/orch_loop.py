"""ReAct 工具循环：上下文压缩/预算、LLM 调用与工具执行循环、用量上报。

从 orchestrator.py 拆出。通过 `_o()` 读取 orchestrator 模块属性，保持既有 monkeypatch 接缝生效。
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import inspect
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Mapping, NoReturn, Optional, Sequence, TypedDict

logger = logging.getLogger("app.core.orchestrator")

# P1-5：账本/回调入库前脱敏（模型上下文仍用原文，见调用点注释）
from app.safety.redaction import scrub_secrets  # noqa: E402 - 保持既有 logger 定义在前


def _o() -> Any:
    from app.core import orchestrator as _orch

    return _orch


async def _maybe_compress_context(
    messages: list[Any],
    *,
    state: Optional[Mapping[str, Any]] = None,
    task_id: Optional[int] = None,
    step_order: int = 0,
) -> None:
    """W3.3 / W8.4：模型调用前按真实 token 水位压缩更早历史（**默认关闭**）。

    接入点：ReAct 循环每轮 ``ainvoke`` 之前、P6/C1 总量滑出之后（``_evict_stale_tool_messages``）。
    顺序有讲究：先滑出（只碰 ToolMessage、水位很高），再压缩（assistant/tool 正文 → 摘要行），
    保证同一轮里不会对同一条内容做两种改写。

    安全口径：
      - 关闭时**零改动**：不导入压缩模块、不遍历 ``messages``、不发事件；
      - 开启且超 ``context_compression_trigger_tokens``（Qwen tokenizer 计量）才压缩，
        SystemMessage（含记忆召回段与硬规则）与 HumanMessage（当前任务目标/约束）永不改写，
        工具调用配对不拆；
      - 任何异常 fail-open（沿用原上下文），只记 WARN，绝不阻断任务、绝不影响工具门禁；
      - 事件 ``context_compacted`` 只带 before/after 字符数、条数与策略名，不含任何正文。
    """
    if not bool(getattr(_o().settings, "context_compression_enabled", False)):
        return
    try:
        from app.context.compression import (  # noqa: WPS433 - 关闭时零导入
            CompressionConfig,
            compress_messages,
        )

        config = CompressionConfig.from_settings(_o().settings)
        result = compress_messages(messages, config)
        if result.messages is not messages:
            # 当前实现原地替换；保留这层兼容，避免未来改成返回新列表时静默失效。
            messages[:] = result.messages
        stats = result.stats
        if stats is None:
            return
        logger.info(
            "上下文压缩：before_tokens=%s after_tokens=%s before_chars=%s after_chars=%s "
            "dropped=%s strategy=%s task_id=%s step=%s",
            stats.before_tokens,
            stats.after_tokens,
            stats.before_chars,
            stats.after_chars,
            stats.dropped_messages,
            stats.strategy,
            task_id,
            int(step_order or 0),
        )
        if task_id:
            run_id = str((state or {}).get("run_id") or "")
            await _o()._emit_semantic_event(
                "context_compacted",
                task_id=task_id,
                run_id=run_id,
                # 跨重试稳定：task/run/step + 压缩前字符数（不含随机数/时间戳）。
                semantic_key=(
                    f"compact:{int(task_id)}:{run_id}:"
                    f"{max(0, int(step_order or 0))}:{stats.before_chars}"
                ),
                payload=stats.to_event_payload(),
            )
    except Exception as exc:  # noqa: BLE001 - 压缩是旁路优化，失败必须 fail-open
        logger.warning(
            "上下文压缩失败（fail-open 沿用原上下文）：task_id=%s err=%s",
            task_id,
            type(exc).__name__,
        )


def _effective_context_tokens(agent_config: Optional[_o().AgentConfig]) -> int:
    """有效上下文窗口：Agent 覆盖优先，否则模型最大值；两者都按模型窗口钳制。

    返回 0 表示未知（不执行预算压缩，保持旧的「未配置不动作」行为）。
    """
    if agent_config is None:
        return 0
    agent_max = int(getattr(agent_config, "max_context_tokens", 0) or 0)
    model_window = int(getattr(agent_config, "model_context_window", 0) or 0)
    effective = agent_max if agent_max > 0 else model_window
    if effective <= 0:
        return 0
    if model_window > 0:
        effective = min(effective, model_window)
    return effective


async def _maybe_enforce_context_budget(
    messages: list[Any],
    *,
    agent_config: Optional[_o().AgentConfig] = None,
    state: Optional[Mapping[str, Any]] = None,
    task_id: Optional[int] = None,
    step_order: int = 0,
) -> None:
    """Agent 级 token 预算（Token Budget v1）。

    接入点：``_maybe_compress_context`` 之后、``ainvoke`` 之前。
    有效窗口 = Agent 覆盖（``max_context_tokens``）否则模型最大窗口（``model_context_window``），
    并整体钳制到模型窗口；两者都未知时零改动、零事件（沿用旧的「未配置不动作」口径）。
    system / 所有 user / 最近 N 条永不改写或删除；工具调用与 ToolMessage 整组处理；
    任何异常 fail-open，只记 WARN。
    """
    max_tokens = _effective_context_tokens(agent_config)
    if max_tokens <= 0:
        return
    try:
        from app.context.budget import BudgetConfig, enforce_budget  # noqa: WPS433

        result = enforce_budget(messages, BudgetConfig(max_tokens=max_tokens))
        if result.messages is not messages:
            messages[:] = result.messages
        stats = result.stats
        if stats is None:
            return
        logger.info(
            "上下文预算：before=%s after=%s max=%s summarized=%s dropped=%s task_id=%s step=%s",
            stats.before_tokens,
            stats.after_tokens,
            stats.max_context_tokens,
            stats.summarized_messages,
            stats.dropped_messages,
            task_id,
            int(step_order or 0),
        )
        if task_id:
            run_id = str((state or {}).get("run_id") or "")
            await _o()._emit_semantic_event(
                "context_budget_applied",
                task_id=task_id,
                run_id=run_id,
                semantic_key=(
                    f"budget:{int(task_id)}:{run_id}:"
                    f"{max(0, int(step_order or 0))}:{stats.before_tokens}"
                ),
                payload=stats.to_event_payload(),
            )
    except Exception as exc:  # noqa: BLE001 - 预算是旁路优化，失败必须 fail-open
        logger.warning(
            "上下文预算失败（fail-open 沿用原上下文）：task_id=%s err=%s",
            task_id,
            type(exc).__name__,
        )


async def _call_llm_for_reply(
    agent_config: _o().AgentConfig,
    conversation_history: list[dict[str, str]],
    *,
    workspace_path: str = "",
    agent_id: Optional[int] = None,
    task_id: Optional[int] = None,
    state: Optional[_o().TaskGraphState] = None,
    plan_steps: Optional[list[dict[str, Any]]] = None,
    plan_progress: Optional[list[dict[str, Any]]] = None,
    trace: Optional[list[dict[str, Any]]] = None,
    budget: Optional[dict[str, Any]] = None,
    verifications: Optional[list[_o().VerificationResult]] = None,
    seed: Optional[Mapping[str, Any]] = None,
) -> str:
    """调 LLM 生成最终回复：**ReAct 工具循环**（P1 落地设计 §5.2 / §5.3）。

    LA-13：``state.workspace_paths`` 为分组多文件夹白名单（缺省回退 [workspace_path]）。

    【§5.3 二选一的抉择】：本实现选用 **百炼原生 tool calling**（``model.bind_tools``），
    而非手写 plan/reflect 结构。理由：① registry 的工具元数据（``ToolSpec.parameters``）
    可直接生成 OpenAI function schema，无需另写一套解析器；② 原生 tool calling 由模型
    自主决定调用与终止，配合 ``max_turns`` 上限即可防死循环；③ 与 ``intent.py`` 已采用的
    ``function_calling`` 承载 schema 的做法一致。

    循环约定：
      - 工具集 = ``agent_config.tools`` ∩ ``registry.list_enabled()``，执行前逐个过
        ``registry.assert_invokable`` 门禁（不复制任何工具实现）；
      - 每轮 LLM 返回 ``tool_calls`` 则逐个执行、以 ``ToolMessage`` 回填，直到无 ``tool_calls``；
      - ``ToolMessage`` 进上下文前按 P6/C1 折叠（单条上限 ``tool_context_max_chars``，
        总量水位 ``react_context_max_chars`` 超限则最旧的滑出），审计与回调数据不受影响；
      - 循环轮数受 ``agent_config.max_turns`` 限制（防死循环）；达到上限后强制汇总；
      - R-01 失败不杀任务：工具业务异常/超时/门禁拒绝一律转 ``ToolResult(ok=False)``
        回灌模型并继续；仅取消（``CancelledError``）与撤权（``MandateRevokedError``）
        原样上抛。同一 ``(tool, args)`` 连续失败 3 次即熔断退出并给出「工具不可用」汇总。
    """
    from app.core.llm import build_chat_model
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
    from app.safety.sandbox_guard import PathNotAllowedError
    from app.tools.registry import get_tool_registry

    registry = get_tool_registry()
    # WB-8：delegate 子 run 的有效工具再按 allowlist 收紧（D7）；旧路径 state 无该字段 = 不收紧。
    # WB-10：delegate 子 run 严格过滤（空 allowlist = 无工具），并在执行前二次取交集。
    state_view = state or {}
    delegate_child = bool(state_view.get("delegate_child") or state_view.get("context_isolated"))
    tool_allowlist = [
        str(code) for code in (state_view.get("tool_allowlist") or []) if str(code).strip()
    ]
    effective_tool_set = set(tool_allowlist)
    # WB-15 C1：state 里只要有 permission_mode 就取 min(父全局, 模式)（团队通道会传）；
    # delegate 子 run 行为不变（其 permission_mode 本就写在 state 中）。
    child_mode = str(state_view.get("permission_mode") or "")
    # 只有顶层用户任务可以直接采用选择的模式；团队成员/委派/父子任务仍只收紧。
    user_task_mode = bool(child_mode) and not delegate_child and not (
        state_view.get("approval_task_id") or state_view.get("parent_task_id")
    )
    danger_full_access = user_task_mode and child_mode == "danger_full_access"
    # WB-4 收口：步骤事件回填 run 归属（Java 侧 task_events.run_id；缺失时保持 NULL）。
    step_run_id = str(state_view.get("run_id") or "").strip() or None
    # WB-2b：flag 开启时懒连接 MCP server，并把工具合并进 registry（失败只告警）。
    # 2026-12-11：Java 下发的 per-agent ``mcp_servers`` 优先（None=旧口径回落环境配置；
    # [] = 该 Agent 明确无 MCP，不得沿用上一个 Agent 的工具目录）。
    agent_mcp_servers = getattr(agent_config, "mcp_servers", None)
    mcp_enabled = bool(agent_mcp_servers) or bool(getattr(_o().settings, "ag_mcp_enabled", False))
    if mcp_enabled:
        try:
            from app.mcp import runtime as mcp_runtime  # noqa: WPS433

            await mcp_runtime.load_mcp_tools(_o().settings, agent_servers=agent_mcp_servers)
            registry.merge_external_tools(mcp_runtime.cached_tool_specs())
        except Exception as exc:  # noqa: BLE001 - MCP 不可用不得阻断任务
            logger.warning("MCP 工具加载失败（按无 MCP 工具继续）：%s", type(exc).__name__)
    specs = _select_enabled_skill_specs(
        agent_config,
        registry,
        tool_allowlist,
        strict=delegate_child,
        include_delegate=(
            bool(getattr(_o().settings, "ag_subagent_delegate_enabled", False))
            and not delegate_child
            and state_view.get("parent_task_id") is None
        ),
        include_mcp=mcp_enabled,
    )
    tool_codes = {spec.code for spec in specs}
    # Plan 模式（只读）：只允许只读工具 + ask_user/todo；写/执行/外部副作用一律拒绝。
    plan_mode = str(state_view.get("command_mode") or "") == "plan"
    plan_mode_tools: frozenset[str] = frozenset()
    if plan_mode:
        from app.tools.retry_policy import READ_ONLY_TOOLS  # noqa: WPS433

        plan_mode_tools = frozenset(READ_ONLY_TOOLS | {"ask_user", "todo"})

    # chat 档即默认档（settings.bailian_model，D10）；工具循环属非推理节点，
    # llm.py 已对非 reasoning 档硬关闭思考模式（§5.3）。
    model = build_chat_model(
        "chat",
        temperature=agent_config.temperature,
        **_o()._agent_llm_override(agent_config, "chat"),
    )
    tool_schemas = _o()._build_tool_schemas(specs) if specs else []
    bound_model = model.bind_tools(tool_schemas) if specs else model

    messages: list[Any] = []
    # 组装系统提示词：Agent 配置 + 工作区上下文（模板集中在 prompts/react.py）
    memory_context = str(state_view.get("memory_recall_context") or "").strip()
    plan_instruction_text = str(state_view.get("plan_instruction") or "").strip()[
        :_o().PLAN_INSTRUCTION_MAX_CHARS
    ]
    ag_context_text = ""
    if bool(getattr(_o().settings, "ag_context_enabled", False)) and workspace_path:
        try:
            from app.context import collect_context  # noqa: WPS433

            state_input = str((state or {}).get("input_text") or "")
            user_rules = str(getattr(_o().settings, "ag_context_user_rules_path", "") or "").strip()
            context_budget = max(
                1, int(getattr(_o().settings, "ag_context_budget_chars", 12000))
            )
            raw_workspace_paths = list(state_view.get("workspace_paths") or [])
            extra_roots = [
                str(path)
                for path in raw_workspace_paths
                if str(path or "").strip() and str(path) != str(workspace_path)
            ]
            bundle = collect_context(
                workspace_root=workspace_path,
                input_text=state_input,
                target_paths=(),
                user_rules_path=user_rules or None,
                budget_chars=context_budget,
                max_files=max(1, int(getattr(_o().settings, "ag_context_max_files", 2000))),
                max_file_bytes=max(1, int(getattr(_o().settings, "ag_context_max_file_bytes", 262144))),
                extra_roots=extra_roots,
            )
            if bundle.text:
                ag_context_text = bundle.text
            # V2-A4 审计：命中只记来源/citation/hash/规则名，不含正文或密钥；
            # 该日志不改变任何审批/工具门禁（文本命中 ≠ 放行）。
            for finding in getattr(bundle, "injections", ()):
                logger.warning(
                    "AG-2 上下文疑似注入（仅告警/审计）：trust=%s source_kind=%s "
                    "citation=%s sha256=%s rules=%s score=%.2f",
                    finding.trust,
                    finding.source_kind,
                    finding.citation,
                    finding.sha256,
                    ",".join(finding.rules),
                    finding.score,
                )
            for source in getattr(bundle, "sources", ()):
                logger.info(
                    "AG-2 上下文来源：trust=%s source_kind=%s citation=%s "
                    "sha256=%s truncated=%s chars=%s",
                    source.trust,
                    source.source_kind,
                    source.citation,
                    source.sha256,
                    source.truncated,
                    source.chars,
                )
            if bundle.truncated:
                logger.info(
                    "AG-2 上下文已截断：budget_chars=%s sources=%s",
                    context_budget,
                    len(getattr(bundle, "sources", ())),
                )
        except Exception as exc:  # noqa: BLE001 - 上下文失败不阻断任务
            logger.warning("AG-2 上下文组装失败（降级为空）：%s", type(exc).__name__)
    system_text = _o().render_react_system_prompt(
        agent_system_prompt=agent_config.system_prompt or "",
        workspace_path=workspace_path,
        workspace_paths=list(state_view.get("workspace_paths") or []) or None,
        memory_context=memory_context,
        command_mode=str(state_view.get("command_mode") or ""),
        plan_steps=plan_steps,
        plan_instruction_text=plan_instruction_text,
        plan_strict_tools=state_view.get("plan_strict_tools"),
        ag_context_text=ag_context_text,
        skills=getattr(agent_config, "skills", []) or [],
        react_parallel_readonly_enabled=bool(
            getattr(_o().settings, "react_parallel_readonly_enabled", False)
        ),
        plan_mode=plan_mode,
        clarify_answers=dict(state_view.get("clarify_answers") or {}),
        clarify_assumptions=list(state_view.get("clarify_assumptions") or []),
        clarify_new_intents=list(state_view.get("clarify_new_intents") or []),
        clarify_degraded=bool(state_view.get("clarify_degraded")),
    )
    messages.append(SystemMessage(content=system_text))
    # P0.3：记录本次请求的稳定前缀（system + 工具 schema），供缓存 A/B。
    prefix_hash = _compute_prefix_hash(system_text, tool_schemas)
    for msg in conversation_history:
        role = msg.get("role")
        if role == "user":
            messages.append(HumanMessage(content=msg.get("content", "")))
        elif role == "assistant":
            messages.append(AIMessage(content=msg.get("content", "")))

    max_turns = max(1, int(agent_config.max_turns or 1))
    final_text: Optional[str] = None
    step_order = 0
    # R-01：同 (tool, args_hash) 连续失败熔断（成功一次即清零）。
    failure_streak_key: Optional[tuple[str, str]] = None
    failure_streak_count = 0
    # P1.2：同任务内只读工具「同参成功」集合；写/执行后清空，防止读到旧文件。
    readonly_success_keys: set[tuple[str, str]] = set()
    # 成本护栏：单任务只读工具调用计数（达到上限后跳过后续只读调用并强制汇总）。
    readonly_counted_tools = set(_o().READONLY_BATCH_TOOLS) | {"office_read"}
    readonly_calls_count = 0
    readonly_limit = max(
        0, int(getattr(_o().settings, "react_max_readonly_calls_per_task", 0) or 0)
    )
    readonly_limit_reached = False
    # Plan 模式：输出最终计划前必须至少调用一次 ask_user；只催一次，防死循环。
    ask_user_called = False
    plan_ask_nudged = False
    # 下一轮强制模型选择 ask_user（tool_choice），避免它只把问题写在正文里。
    force_ask_user_next = False

    def _note_tool_failure(tool: str, args: Mapping[str, Any]) -> int:
        nonlocal failure_streak_key, failure_streak_count
        key = (tool, _o().args_fingerprint(args))
        if failure_streak_key == key:
            failure_streak_count += 1
        else:
            failure_streak_key = key
            failure_streak_count = 1
        return failure_streak_count

    async def _record_reasoning(text: str, started: float) -> None:
        """思考链：把模型真实思考/意图落成一条无工具步骤（空文本不落，绝不补造）。"""
        nonlocal step_order
        summary = _reasoning_summary(text)
        if not (text and summary):
            return
        step_order += 1
        reasoning_step = step_order
        if state is not None:
            await _o()._emit_task_progress(
                state,
                step_order=reasoning_step,
                total_steps=max(max_turns, reasoning_step),
                progress=min(90, 50 + reasoning_step * 10),
                step_description=summary,
                tool_used="",
            )
        if task_id is not None:
            await _o()._report_task_step(
                task_id=task_id,
                run_id=step_run_id,
                step_order=reasoning_step,
                description=summary,
                status="done",
                step_type="subaction",
                output_result=text,
                duration_ms=int((_o().time.perf_counter() - started) * 1000),
            )

    if seed is not None:
        # AA-18 resume：直接复用暂停前的消息/轮次/熔断计数，避免重建上下文与重放工具。
        seeded_messages = seed.get("messages")
        if isinstance(seeded_messages, list) and seeded_messages:
            messages = list(seeded_messages)
        step_order = int(seed.get("step_order") or 0)
        raw_key = seed.get("failure_streak_key")
        if isinstance(raw_key, (list, tuple)) and len(raw_key) == 2:
            failure_streak_key = (str(raw_key[0]), str(raw_key[1]))
            failure_streak_count = int(seed.get("failure_streak_count") or 0)

    from app.core import steer  # noqa: WPS433

    # 2026-12-16 修复（P1-1）：上下文 token 基线。
    # usage 缺失时只按「本轮增量」估算，不再把 system/history/工具结果整条重复计入每一轮。
    prev_context_tokens = 0

    mode_override_noticed = False
    for _turn in range(max_turns):
        # Plan → Goal 运行中切换（2026-12-22）：用户确认切回执行后，从下一轮开始解除只读门禁。
        if plan_mode and task_id is not None:
            try:
                from app.core.state import get_task_mode_override  # noqa: WPS433

                if await get_task_mode_override(int(task_id)) == "goal":
                    plan_mode = False
                    if not mode_override_noticed:
                        mode_override_noticed = True
                        messages.append(
                            SystemMessage(
                                content=(
                                    "【模式切换（优先级高于先前的 Plan 只读说明）】用户已确认切回执行模式："
                                    "此前 Plan 只读限制即刻解除，现在可以调用写入/执行工具完成已确认的计划；"
                                    "仍须遵守当前权限、审批与工作区边界，不得超出用户确认的步骤范围。"
                                )
                            )
                        )
                        logger.info(
                            "任务运行中切回执行模式：task_id=%s（Plan 只读门禁已解除）", task_id
                        )
            except Exception as exc:  # noqa: BLE001 - 读取覆盖失败按仍为 Plan 处理
                logger.debug("读取任务模式覆盖失败（忽略）：%s", type(exc).__name__)
        # V3-P 安全点：每轮 LLM 调用（新一轮动作）前重校验授权（子 run 同时校验父授权）。
        _o()._assert_child_mandates_active(state, task_id)
        if task_id is not None and int(task_id) in _o()._pause_requested:
            # AA-18：只在上一个 turn 的工具批次全部完成后暂停；快照可持久化到 checkpoint。
            _o()._pause_requested.discard(int(task_id))
            raise _o().PauseRequested(
                {
                    "messages": copy.deepcopy(messages),
                    "tool_trace": copy.deepcopy(trace or []),
                    "plan_progress": copy.deepcopy(plan_progress or []),
                    "verification_blockers": [
                        item.to_dict() for item in (verifications or [])
                    ],
                    "plan_steps": copy.deepcopy(plan_steps or []),
                    "budget": copy.deepcopy(budget or {}),
                    "step_order": int(step_order),
                    "failure_streak_key": list(failure_streak_key)
                    if failure_streak_key
                    else None,
                    "failure_streak_count": int(failure_streak_count),
                }
            )
        # SE-7B：turn 边界注入插话（上次工具回填已完成、下次 LLM 调用未开始；禁 mid-token）。
        if state is not None and task_id is not None:
            injected = await steer.inject_at_boundary(state, step_order=max(1, step_order))
            for item in injected:
                messages.append(HumanMessage(content=steer.context_message(item)))
            if injected:
                # SE-7B：APPLIED 同步落库（幂等 request_id），刷新后可回放 steered badge。
                await _o()._persist_steered_messages(state, injected)
                if steer.consume_replan_hint(int(task_id)):
                    messages.append(
                        SystemMessage(
                            content="[用户插话] 执行中补充了新的要求；后续步骤可据此调整计划。"
                        )
                    )
        # P6/C1：单条已折叠仍可能因轮次累积打满窗口，发送前先做总量水位保护。
        _o()._evict_stale_tool_messages(messages)
        # W3.3/W8.4：滑出之后再对更早历史做一次确定性压缩（默认关闭；关闭时零改动）。
        # 只压 assistant/tool 正文，system/记忆/当前任务与最近 N 条不动；失败 fail-open。
        await _maybe_compress_context(
            messages, state=state, task_id=task_id, step_order=step_order
        )
        # Agent 级 token 预算：未配置 max_context_tokens 时零改动。
        await _maybe_enforce_context_budget(
            messages,
            agent_config=agent_config,
            state=state,
            task_id=task_id,
            step_order=step_order,
        )
        # 预算预检：恢复/重试时若预算已耗尽，不得再发起新一轮 LLM 调用
        if budget is not None:
            _pre_limit = budget.get("limit")
            if _pre_limit and int(_pre_limit) > 0 and int(budget.get("used") or 0) >= int(_pre_limit):
                budget["exceeded"] = True
                final_text = (
                    f"⛔ 已达 token 预算上限（{int(budget.get('used') or 0)} / {_pre_limit}），"
                    "已停止执行；请基于已完成部分核对结果，或调高预算后重新发起任务。"
                )
                messages.append(AIMessage(content=final_text))
                break
        turn_started = _o().time.perf_counter()

        async def _on_network_retry(
            attempt: int, max_attempts: int, delay: float, decision: Any
        ) -> None:
            logger.warning(
                "LLM 网络重试：task_id=%s attempt=%s/%s delay=%.1fs reason=%s",
                task_id, attempt, max_attempts, delay, decision.reason,
            )
            if state is not None:
                await _o()._emit_task_progress(
                    state,
                    step_order=max(1, step_order),
                    total_steps=max(max_turns, step_order + 1),
                    progress=min(90, 40 + step_order * 5),
                    step_description=(
                        f"网络异常，{delay:.0f} 秒后重试"
                        f"（{attempt}/{max_attempts}）：{decision.reason}"
                    ),
                    tool_used="network_retry",
                )

        async def _invoke_llm() -> Any:
            target = bound_model
            forced = False
            if force_ask_user_next and specs:
                try:
                    target = model.bind_tools(tool_schemas, tool_choice="ask_user")
                    forced = True
                except Exception:  # noqa: BLE001 - 不支持 tool_choice 时回退普通调用
                    target = bound_model
                    forced = False

            async def _call(model_to_use: Any) -> Any:
                stream_state = state if isinstance(state, dict) else None
                stream_session_id = str((stream_state or {}).get("session_id") or "")
                raw_agent_id = (stream_state or {}).get("agent_id")
                stream_agent_id = int(raw_agent_id if raw_agent_id is not None else (agent_id or 0))
                streaming = bool(
                    getattr(_o().settings, "llm_streaming_enabled", True)
                    and stream_state is not None
                    and not stream_state.get("context_isolated")
                    and task_id is not None
                    and stream_session_id
                    and callable(getattr(model_to_use, "astream", None))
                )

                async def _ainvoke_once() -> Any:
                    if task_id is not None:
                        # SE-7B 临界区：LLM 生成中受理插话只回 pending，不发 APPLIED。
                        async with steer.critical_section(int(task_id)):
                            return await model_to_use.ainvoke(messages)
                    return await model_to_use.ainvoke(messages)

                if not streaming:
                    return await _ainvoke_once()

                message_id = f"stream-{uuid.uuid4().hex}"
                emitted = False
                aggregated: Any = None

                async def _consume_stream() -> Any:
                    nonlocal aggregated, emitted
                    async for chunk in model_to_use.astream(messages):
                        try:
                            aggregated = chunk if aggregated is None else aggregated + chunk
                        except TypeError:
                            aggregated = chunk
                        text = _o()._chunk_text(chunk)
                        if text:
                            emitted = True
                            await _o()._emit_assistant_delta(
                                stream_state,
                                task_id=int(task_id),
                                agent_id=stream_agent_id,
                                session_id=stream_session_id,
                                message_id=message_id,
                                delta=text,
                            )
                    return aggregated

                try:
                    if task_id is not None:
                        async with steer.critical_section(int(task_id)):
                            final_chunk = await _consume_stream()
                    else:
                        final_chunk = await _consume_stream()
                    if final_chunk is None:
                        raise ValueError("LLM 流式响应为空")
                    has_tool_calls = bool(getattr(final_chunk, "tool_calls", None))
                    try:
                        await _o()._emit_assistant_delta(
                            stream_state,
                            task_id=int(task_id),
                            agent_id=stream_agent_id,
                            session_id=stream_session_id,
                            message_id=message_id,
                            delta="",
                            done=True,
                            discard=has_tool_calls,
                        )
                    except Exception:  # noqa: BLE001 - 收敛帧失败不影响主流程
                        logger.debug("assistant_delta 收敛帧发送失败", exc_info=True)
                    return final_chunk
                except Exception:  # noqa: BLE001 - 流式不可用时回退普通调用
                    if not emitted:
                        # 尚未产出任何增量（模型/Mock 不支持 astream 等）→ 回退 ainvoke
                        return await _ainvoke_once()
                    try:
                        await _o()._emit_assistant_delta(
                            stream_state,
                            task_id=int(task_id),
                            agent_id=stream_agent_id,
                            session_id=stream_session_id,
                            message_id=message_id,
                            delta="",
                            done=True,
                            discard=True,
                        )
                    except Exception:  # noqa: BLE001 - 清理帧失败不覆盖原始异常
                        logger.debug("assistant_delta 清理帧发送失败", exc_info=True)
                    raise

            try:
                return await _call(target)
            except Exception:  # noqa: BLE001 - 强制 tool_choice 被供应商拒绝时回退
                if not forced:
                    raise
                logger.warning(
                    "强制 ask_user 的 tool_choice 调用失败，回退普通工具调用：task_id=%s",
                    task_id,
                )
                return await _call(bound_model)

        try:
            ai = await _o().retry_async(
                _invoke_llm,
                operation_name="LLM 调用",
                on_retry=_on_network_retry,
            )
        except _o().NetworkRetryExhausted as exc:
            if state is not None:
                await _o()._emit_task_progress(
                    state,
                    step_order=max(1, step_order),
                    total_steps=max(max_turns, step_order + 1),
                    progress=90,
                    step_description=str(exc),
                    tool_used="network_retry",
                )
            raise
        # 强制 ask_user 只作用于这一轮；下一轮恢复常规工具选择。
        force_ask_user_next = False
        # 每次调用都记一条用量：成本看板的数据源，缺 usage 时如实标 is_estimated
        reported = await _report_llm_usage_from_message(
            ai,
            fallback_model=agent_config.model_name,
            task_id=task_id,
            agent_id=agent_id,
            user_id=(state or {}).get("user_id"),
            duration_ms=int((_o().time.perf_counter() - turn_started) * 1000),
            run_id=step_run_id,
            prefix_hash=prefix_hash,
        )
        messages.append(ai)

        # ---- 预算护栏 ----
        # 先累加再判：宁可多花一次调用的钱，也不要在超限后继续跑下一轮。
        # 网关/模型未返回 usage 时用确定性估算兜底，避免预算护栏被静默绕过。
        if budget is not None:
            added = 0
            if reported:
                reported_values = [int(x) for x in reported if x is not None]
                added = sum(reported_values)
            try:
                from app.context.budget import estimate_messages_tokens

                current_context_tokens = estimate_messages_tokens(messages)
            except Exception:  # noqa: BLE001 - 估算失败不阻断主流程
                current_context_tokens = 0
            if added <= 0:
                # usage 缺失：只计本轮新增（当前上下文 - 上一轮基线），首轮基线为 0。
                # 旧实现把整条上下文逐轮累加，几轮就会误判超限。
                added = max(0, current_context_tokens - prev_context_tokens)
            if current_context_tokens > 0:
                prev_context_tokens = max(prev_context_tokens, current_context_tokens)
            budget["used"] = int(budget.get("used") or 0) + added
            limit = budget.get("limit")
            if limit and int(limit) > 0:
                used = int(budget["used"])
                if not budget.get("warned") and used >= int(limit) * 0.8:
                    budget["warned"] = True
                    if state is not None:
                        await _o()._emit_task_progress(
                            state,
                            step_order=max(1, step_order),
                            total_steps=max(max_turns, step_order + 1),
                            progress=min(90, 50 + step_order * 10),
                            step_description=f"预算已用 {used} / {limit} token",
                            tool_used="budget",
                        )
                if used >= int(limit):
                    budget["exceeded"] = True
                    final_text = (
                        f"⛔ 已达 token 预算上限（{used} / {limit}），已停止执行；"
                        "请基于已完成部分核对结果，或调高预算后重新发起任务。"
                    )
                    messages.append(AIMessage(content=final_text))
                    break
        tool_calls = list(getattr(ai, "tool_calls", None) or [])
        if not tool_calls:
            if plan_mode and not ask_user_called and not plan_ask_nudged:
                plan_ask_nudged = True
                force_ask_user_next = True
                messages.append(
                    SystemMessage(
                        content=(
                            "[Plan 模式硬性要求] 你还没有向用户确认任何细节。"
                            "现在必须调用 ask_user 提出 1-3 个待确认问题（尽量给选项），"
                            "等用户回答后再输出最终计划；不要直接给最终计划。"
                        )
                    )
                )
                continue
            final_text = _message_text(getattr(ai, "content", ""))
            # 最终回答轮：原生 reasoning_content 同样落思考链；
            # 不回退正文，避免把最终答案当「思考」重复展示。
            await _record_reasoning(
                _reasoning_text_from_ai(ai, fallback_to_content=False), turn_started
            )
            break

        # P1：只读工具可同轮批量；含写/执行/审批的混合批次只执行第一个，
        # 其余逐个回灌 ToolMessage（保留 tool_call_id 配对），下一轮再单独发起。
        if getattr(_o().settings, "react_parallel_readonly_enabled", False):
            tool_calls, skipped_calls = _o()._split_tool_batch(tool_calls)
            for skipped_call in skipped_calls:
                logger.info(
                    "同轮混合工具批次已拆分：task_id=%s skipped_tool=%s",
                    task_id, skipped_call.get("name"),
                )
                messages.append(
                    ToolMessage(
                        content=(
                            "[同一轮只允许一个写/执行/审批动作；该调用已跳过。"
                            "请下一轮单独发起，或先把当前只读结果消化后再决定。]"
                        ),
                        tool_call_id=skipped_call.get("id"),
                    )
                )

        # 思考链：把「调用工具前的意图/推理」落成一条无工具步骤。
        # 只记录真实模型输出（reasoning_content 或 content），不生成、不补造。
        turn_reasoning_text = _reasoning_text_from_ai(ai)
        await _record_reasoning(turn_reasoning_text, turn_started)
        turn_intent = _reasoning_summary(turn_reasoning_text)

        for call in tool_calls:
            name = call.get("name") or ""
            raw_args = call.get("args") or {}
            call_id = call.get("id")
            tool_call_id = str(call_id or "")
            event_step = step_order + 1

            # 只允许调用本次绑定的技能集（防模型幻觉出未授权/未绑定工具）
            if name not in tool_codes:
                # WB-3d：blocked 替代 started（工具未执行，不得先报 started）。
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="tool_unbound",
                )
                messages.append(
                    ToolMessage(
                        content=f"[工具 {name} 未在本 Agent 的技能范围内，已忽略]",
                        tool_call_id=call_id,
                    )
                )
                continue

            # Plan 模式只读门禁：写文件/执行命令/外部写操作一律不执行，
            # 把「为什么拒绝 + 正确做法」回灌给模型，避免它换个工具继续尝试。
            if plan_mode and name not in plan_mode_tools:
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="plan_mode_readonly",
                )
                messages.append(
                    ToolMessage(
                        content=(
                            f"[Plan 模式只读：工具 {name} 会产生写入、执行或外部副作用，已拒绝。"
                            "请改用只读工具（搜索/读取/网页检索）；"
                            "需要用户拍板时调用 ask_user。]"
                        ),
                        tool_call_id=call_id,
                    )
                )
                continue

            # 调用前必过 registry 门禁（工具不存在 / P0-P1 禁用均在此拦下）
            try:
                spec = registry.assert_invokable(name)
            except Exception:
                # 未登记/被阶段门禁拦截：行为不变（原异常继续上抛），只补 blocked 证据。
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="tool_not_invokable",
                )
                raise
            handler = spec.handler
            if handler is None:
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="tool_unavailable",
                )
                messages.append(
                    ToolMessage(content=f"[工具 {name} 当前不可执行]", tool_call_id=call_id)
                )
                continue

            # 只保留工具声明过的参数，防止模型多传字段导致 TypeError
            # WB-2b：MCP 工具的入参由服务器的 inputSchema 定义（可能声明
            # additionalProperties），不能按内置元数据裁剪，否则静默丢参数。
            # R-11P：exec 的声明式 expected_path 不在 registry 参数里，但必须进入
            # call_args 交给写后校验（handler 调用前会被剥离，不改执行语义）。
            if _o()._is_mcp_tool(name):
                call_args = dict(raw_args)
            else:
                allowed_keys = set(spec.parameters) | set(
                    _o()._DECLARATIVE_TOOL_PARAMS.get(name, {})
                )
                call_args = {
                    k: v for k, v in dict(raw_args).items() if k in allowed_keys
                }

            # ---- WB-10 / D7 双保险：执行前再按「有效工具集」取一次交集 ----
            # 技能集在循环入口已过滤；这里对每个调用再核一次，防入口/状态漂移导致扩权。
            if delegate_child and name not in effective_tool_set:
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="tool_not_allowlisted",
                )
                messages.append(
                    ToolMessage(
                        content=f"[工具 {name} 不在子任务的有效工具集内，已忽略]",
                        tool_call_id=call_id,
                    )
                )
                continue

            # ---- 成本护栏：单任务只读工具调用上限 ----
            # 达到上限后不再执行新的只读调用（逐个回灌 ToolMessage 保持 tool_call 配对），
            # 本批工具处理完即强制汇总收口，避免遍历整个工作区导致步数/token 失控。
            if (
                readonly_limit > 0
                and name in readonly_counted_tools
                and readonly_calls_count >= readonly_limit
            ):
                readonly_limit_reached = True
                messages.append(
                    ToolMessage(
                        content=(
                            f"[已达到本任务只读工具调用上限（{readonly_limit} 次），"
                            f"本次 {name} 未执行。请不要再检索或读取，"
                            "立即基于已有信息给出最终回复。]"
                        ),
                        tool_call_id=call_id,
                        name=name,
                    )
                )
                step_order += 1
                if state is not None:
                    await _o()._emit_task_progress(
                        state,
                        step_order=step_order,
                        total_steps=max(max_turns, step_order),
                        progress=min(90, 50 + step_order * 10),
                        step_description="已达到只读工具调用上限，停止继续检索",
                        tool_used=name,
                        step_type=_o()._derive_step_type(name),
                    )
                if task_id is not None:
                    await _o()._report_task_step(
                        task_id=task_id,
                        run_id=step_run_id,
                        step_order=step_order,
                        description="已达到只读工具调用上限，跳过该次调用",
                        status="skipped",
                        step_type=_o()._derive_step_type(name),
                        tool_used=name,
                        input_params=call_args,
                        output_result=(
                            f"已达到本任务只读工具调用上限（{readonly_limit} 次），未执行"
                        ),
                        duration_ms=0,
                    )
                logger.info(
                    "只读工具调用达到上限：task_id=%s tool=%s limit=%s",
                    task_id, name, readonly_limit,
                )
                continue

            # ---- R-02P-Strict 计划门禁（必须先于权限策略/审批）----
            # 用户 edit 计划即把「计划」升级为约束：只允许计划内具体工具；计划外工具
            # 不执行 handler（不写盘/不调外部），只回灌 ToolMessage 让模型收口。
            # 不加 failed 验证、不终止任务（用户目标可能已被改为只读，任务应正常收尾）。
            strict_tools_state = state_view.get("plan_strict_tools")
            if strict_tools_state is not None:
                allowed_tools = sorted(
                    str(item) for item in strict_tools_state if str(item).strip()
                )
                if name not in allowed_tools:
                    allowed_text = "、".join(allowed_tools) or "无（仅纯回答）"
                    messages.append(
                        ToolMessage(
                            content=(
                                f"[计划已被用户编辑：只允许 {allowed_text}；"
                                f"{name} 不在计划内，已跳过（计划外工具）。"
                                "不要重试；用计划内工具完成或直接说明。]"
                            ),
                            tool_call_id=call_id,
                        )
                    )
                    if trace is not None:
                        trace.append({
                            "tool": name,
                            "ok": False,
                            "elapsed_ms": 0,
                            "args": call_args,
                            "message": "计划外工具已跳过",
                            "data": None,
                        })
                    step_order += 1
                    if state is not None:
                        await _o()._emit_task_progress(
                            state,
                            step_order=step_order,
                            total_steps=max(max_turns, step_order),
                            progress=min(90, 50 + step_order * 10),
                            step_description=f"{name} 不在执行计划内，已跳过",
                            tool_used=name,
                        )
                    if task_id is not None:
                        await _o()._report_task_step(
                            task_id=task_id,
                            run_id=step_run_id,
                            step_order=step_order,
                            description=f"{name} 不在执行计划内，已跳过",
                            status="skipped",
                            tool_used=name,
                            input_params=call_args,
                            output_result="计划外工具已跳过",
                            duration_ms=0,
                        )
                    logger.info(
                        "计划门禁跳过计划外工具：task_id=%s tool=%s allowed=%s",
                        task_id, name, allowed_tools,
                    )
                    continue

            # ---- AG-3 权限策略（R-03：默认 enforce；shadow 只记录，enforce/require 才拦截） ----
            policy_decision = _o()._evaluate_permission_policy(
                name,
                call_args,
                workspace_path,
                workspace_paths=list((state or {}).get("workspace_paths") or []) or None,
                child_mode=child_mode or None,
                authoritative_mode=user_task_mode,
                # WB-15 C1：团队通道用 state.permission_mode 强制策略层；
                # 旧路径（无 mode）仍不依赖 ag_permission_enabled，行为不变。
                require=delegate_child or bool(child_mode),
            )
            if policy_decision is not None and policy_decision.effect.value == "deny":
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="policy_deny",
                )
                messages.append(
                    ToolMessage(
                        content=f"[权限策略拒绝：{policy_decision.reason}]",
                        tool_call_id=call_id,
                    )
                )
                if trace is not None:
                    trace.append({
                        "tool": name,
                        "ok": False,
                        "elapsed_ms": 0,
                        "args": call_args,
                        "message": f"权限策略拒绝：{policy_decision.reason}",
                        "data": None,
                    })
                logger.info(
                    "权限策略拒绝：task_id=%s tool=%s rule=%s reason=%s",
                    task_id, name, policy_decision.rule_id, policy_decision.reason,
                )
                blocked = _o().verification_for_blocked_tool(
                    name, f"权限策略拒绝：{policy_decision.reason}"
                )
                if blocked is not None and verifications is not None:
                    verifications.append(blocked)
                    await _o()._emit_verification_event(
                        task_id=task_id,
                        state=state,
                        step_order=event_step,
                        tool=name,
                        tool_call_id=tool_call_id,
                        verification=blocked,
                    )
                continue

            policy_ask = (
                policy_decision is not None and policy_decision.effect.value == "ask"
            )
            if policy_ask and (task_id is None or state is None):
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="policy_ask_no_context",
                )
                messages.append(
                    ToolMessage(
                        content="[权限策略要求人工确认，但当前无任务上下文，已跳过]",
                        tool_call_id=call_id,
                    )
                )
                blocked = _o().verification_for_blocked_tool(
                    name, "权限策略要求人工确认但无任务上下文，工具未执行"
                )
                if blocked is not None and verifications is not None:
                    verifications.append(blocked)
                    await _o()._emit_verification_event(
                        task_id=task_id,
                        state=state,
                        step_order=event_step,
                        tool=name,
                        tool_call_id=tool_call_id,
                        verification=blocked,
                    )
                continue
            # ---- 操作许可：高风险工具/策略 ask 执行前必须经用户点头 ----
            # WB-2b：MCP 外部工具**一律 ask**（数据会离开本机，读类也不例外）。
            needs_user_approval = _o()._needs_user_approval(
                name,
                policy_ask=policy_ask,
                danger_full_access=danger_full_access,
            )
            if danger_full_access and name in _o()._HIGH_RISK_TOOLS:
                logger.info(
                    "完全访问模式跳过高风险工具许可：task_id=%s tool=%s",
                    task_id, name,
                )
            if needs_user_approval and not _o().settings.tool_permission_enabled:
                # 许可面板关闭时所有需审批工具必须 fail-closed（不能因面板关闭而放行高风险工具）。
                closed_message = (
                    "权限策略要求人工确认，但许可面板已关闭，已跳过"
                    if policy_ask
                    else f"{name} 需要人工许可，但许可面板已关闭，已跳过"
                )
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code=(
                        "policy_ask_panel_closed"
                        if policy_ask
                        else "permission_panel_closed"
                    ),
                )
                messages.append(
                    ToolMessage(
                        content=f"[{closed_message}]",
                        tool_call_id=call_id,
                    )
                )
                blocked = _o().verification_for_blocked_tool(
                    name, f"{closed_message}，工具未执行"
                )
                if blocked is not None and verifications is not None:
                    verifications.append(blocked)
                    await _o()._emit_verification_event(
                        task_id=task_id,
                        state=state,
                        step_order=event_step,
                        tool=name,
                        tool_call_id=tool_call_id,
                        verification=blocked,
                    )
                continue
            # ---- WB-10 / D7：审批集中 leader ----
            # 子 run 有审批人（父任务在线且交互）→ 许可面板/回执归属父任务；
            # headless（无审批人）→ ask/高风险一律 deny(no_approver)，不得默认放行。
            # WB-15 C1：团队成员（非 delegate）也按 state.approval_task_id 归集审批；
            # 旧路径无该键 → 0 → 面板仍归属本任务，行为不变。
            approver_task_id = int(state_view.get("approval_task_id") or 0)
            approver_available = (
                not delegate_child
                or (
                    approver_task_id > 0
                    and bool(state_view.get("interactive", True))
                    and bool(getattr(_o().settings, "tool_permission_enabled", True))
                )
            )
            if needs_user_approval and delegate_child and not approver_available:
                if task_id:
                    # 审计只放引用/枚举：request/task/agent/run/decision/reason，绝不含命令原文。
                    denied_request_id = uuid.uuid4().hex[:12]
                    denied_payload: dict[str, Any] = {
                        "request_id": denied_request_id,
                        "tool": name,
                        "risk": _o()._tool_risk(name),
                        "agent_id": int(state_view.get("agent_id") or 0),
                        "reason": "headless",
                        # R-03：审批事件载荷带 reason_code（Java 侧 reason_code 白名单）。
                        "reason_code": "no_approver",
                    }
                    if approver_task_id > 0:
                        denied_payload["approval_task_id"] = approver_task_id
                    if child_mode:
                        denied_payload["mode"] = child_mode
                    await _o()._emit_semantic_event(
                        "permission_requested",
                        task_id=task_id,
                        run_id=str(state_view.get("run_id") or ""),
                        semantic_key=(
                            f"permission:{int(task_id)}:{denied_request_id}:requested"
                        ),
                        payload=denied_payload,
                        correlation_id=denied_request_id,
                    )
                    await _o()._emit_semantic_event(
                        "permission_decided",
                        task_id=task_id,
                        run_id=str(state_view.get("run_id") or ""),
                        semantic_key=(
                            f"permission:{int(task_id)}:{denied_request_id}:decided"
                        ),
                        payload={
                            "request_id": denied_request_id,
                            "decision": "deny",
                            "reason": "no_approver",
                            "reason_code": "no_approver",
                            "tool": name,
                            "agent_id": int(state_view.get("agent_id") or 0),
                        },
                        correlation_id=denied_request_id,
                    )
                await _o()._emit_tool_call_event(
                    "tool_call_blocked",
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    reason_code="no_approver",
                )
                messages.append(
                    ToolMessage(
                        content=(
                            f"[子任务为 headless 执行，{name} 需要人工确认，已按拒绝处理（no_approver）。"
                            "请改用其他不需要审批的方式，或把该步骤留给父任务。]"
                        ),
                        tool_call_id=call_id,
                    )
                )
                if trace is not None:
                    trace.append({
                        "tool": name,
                        "ok": False,
                        "elapsed_ms": 0,
                        "args": call_args,
                        "message": "headless 子 run 无审批人，已按拒绝处理",
                        "data": None,
                    })
                step_order += 1
                if state is not None:
                    await _o()._emit_task_progress(
                        state,
                        step_order=step_order,
                        total_steps=max(max_turns, step_order),
                        progress=min(90, 50 + step_order * 10),
                        step_description=f"{name} 无审批人已拒绝",
                        tool_used=name,
                    )
                if task_id is not None:
                    await _o()._report_task_step(
                        task_id=task_id,
                        run_id=step_run_id,
                        step_order=step_order,
                        description=f"{name} 无审批人已拒绝",
                        status="skipped",
                        tool_used=name,
                        input_params=call_args,
                        output_result="headless 子 run 无审批人（no_approver）",
                        duration_ms=0,
                    )
                continue
            if needs_user_approval and _o().settings.tool_permission_enabled:
                granted = _o()._task_permission_grants.get(int(task_id or -1), set())
                # policy ask 不被任务级 grant 静默满足；高风险工具沿用既有 grant 语义。
                if policy_ask or name not in granted:
                    decision = await _o()._request_tool_permission(
                        state=state,
                        task_id=task_id,
                        tool=name,
                        args=call_args,
                        workspace_path=workspace_path,
                        reason=(
                            policy_decision.reason
                            if policy_ask and policy_decision is not None
                            else (_o()._mcp_permission_reason(name) if _o()._is_mcp_tool(name) else None)
                        ),
                        risk=_o()._tool_risk(name) if _o()._is_mcp_tool(name) else None,
                        approval_task_id=approver_task_id or None,
                        # V2-A1：带步骤/调用 ID，前端工具卡可映射审批徽标。
                        step_order=event_step,
                        tool_call_id=tool_call_id,
                        # R-03：仅「纯策略触发」的审批在注册时写 policy；高风险工具
                        # 本身就要审批，原因码留给 Java 在用户拒绝/超时时写 user/timeout
                        # （Java COALESCE 不覆盖注册原因，避免 user 被 policy 顶掉）。
                        reason_code=(
                            "policy"
                            if policy_ask
                            and name not in _o()._HIGH_RISK_TOOLS
                            and not _o()._is_mcp_tool(name)
                            else None
                        ),
                    )
                    if decision == "allow_task" and not policy_ask:
                        _o()._task_permission_grants.setdefault(int(task_id or -1), set()).add(name)
                    elif decision == "deny":
                        # R-03：区分 user/timeout/unavailable/no_context/policy 的文案与审计；
                        # 旧测试桩返回普通字符串 "deny" 时按 user（历史语义）处理。
                        denied_view = _o()._approval_denied_view(
                            name,
                            str(getattr(decision, "reason_code", None) or "user"),
                        )
                        await _o()._emit_tool_call_event(
                            "tool_call_blocked",
                            task_id=task_id,
                            state=state,
                            step_order=event_step,
                            tool=name,
                            tool_call_id=tool_call_id,
                            reason_code=denied_view.event_reason_code,
                        )
                        messages.append(
                            ToolMessage(
                                content=denied_view.tool_message,
                                tool_call_id=call_id,
                            )
                        )
                        if trace is not None:
                            trace.append({
                                "tool": name,
                                "ok": False,
                                "elapsed_ms": 0,
                                "args": call_args,
                                "message": denied_view.trace_message,
                                "data": None,
                            })
                        step_order += 1
                        if state is not None:
                            await _o()._emit_task_progress(
                                state,
                                step_order=step_order,
                                total_steps=max(max_turns, step_order),
                                progress=min(90, 50 + step_order * 10),
                                step_description=denied_view.step_description,
                                tool_used=name,
                            )
                        if task_id is not None:
                            await _o()._report_task_step(
                                task_id=task_id,
                                run_id=step_run_id,
                                step_order=step_order,
                                description=denied_view.step_description,
                                status="skipped",
                                tool_used=name,
                                input_params=call_args,
                                output_result=denied_view.output_result,
                                duration_ms=0,
                            )
                        blocked = _o().verification_for_blocked_tool(
                            name, denied_view.verification_reason
                        )
                        if blocked is not None and verifications is not None:
                            verifications.append(blocked)
                            await _o()._emit_verification_event(
                                task_id=task_id,
                                state=state,
                                step_order=event_step,
                                tool=name,
                                tool_call_id=tool_call_id,
                                verification=blocked,
                            )
                        continue

            # V3-P 安全点：每次工具调用前重校验授权（撤销后不再启动任何工具；子 run 含父授权）。
            _o()._assert_child_mandates_active(state, task_id)
            # P1.2：只读工具同参成功过 → 不再执行，返回短提示让模型收口（不重复读旧结果）。
            if (
                getattr(_o().settings, "react_readonly_result_cache_enabled", False)
                and name in _o().READONLY_BATCH_TOOLS
            ):
                cache_key = (name, _o()._tool_args_hash(call_args))
                if cache_key in readonly_success_keys:
                    messages.append(
                        ToolMessage(
                            content=(
                                f"[只读结果未变化：{name} 相同参数已成功执行过，本次复用上次结果、"
                                "未重复执行，也不新增文件/输出。若没有新信息，请直接总结或推进下一步。]"
                            ),
                            tool_call_id=call_id,
                            name=name,
                        )
                    )
                    logger.info(
                        "只读工具同参复用（未执行）：task_id=%s tool=%s", task_id, name
                    )
                    continue
            if name not in _o().READONLY_BATCH_TOOLS:
                # 写/执行一开始就清空只读复用，防写后仍读到旧结果（即使写中途异常）。
                readonly_success_keys.clear()
            # WB-3d：started 在权限/审批通过后、handler 执行前（blocked 分支不会到这里）。
            if name == "ask_user":
                ask_user_called = True
            await _o()._emit_tool_call_event(
                "tool_call_started",
                task_id=task_id,
                state=state,
                step_order=event_step,
                tool=name,
                tool_call_id=tool_call_id,
            )
            try:
                # WB-8：delegate 工具需要父任务上下文（task_id/user_id/state），
                # 以 contextvar 传递，避免改变通用工具调用签名。
                delegate_token = None
                if name == "delegate" and state is not None and task_id is not None:
                    from app.tools.delegate_context import (  # noqa: WPS433
                        DelegateCallContext,
                        set_delegate_context,
                    )

                    # WB-13：把「实时预算对象」注入只读状态视图（state.tokens_used 只在
                    # execute 收尾时回写，工具调用点必须用 budget 的 used/limit 才能拿到
                    # 父剩余预算的最新值）。浅拷贝避免改动 LangGraph 共享 state。
                    delegate_state_view: dict[str, Any] = dict(state)
                    if budget is not None:
                        delegate_state_view["_delegate_budget_limit"] = budget.get("limit")
                        delegate_state_view["_delegate_budget_used"] = int(budget.get("used") or 0)
                    delegate_token = set_delegate_context(
                        DelegateCallContext(
                            task_id=int(task_id),
                            user_id=int(state.get("user_id") or 0),
                            agent_id=int(agent_id or 0),
                            session_id=str(state.get("session_id") or ""),
                            workspace_path=workspace_path or "",
                            parent_task_id=state.get("parent_task_id"),
                            state=delegate_state_view,
                        )
                    )
                try:
                    if task_id is not None:
                        # SE-7B 临界区：工具执行中受理插话只回 pending，离开边界后才注入。
                        async with steer.critical_section(int(task_id)):
                            result = await _o()._call_tool_handler_with_snapshot(
                                handler,
                                name=name,
                                call_args=call_args,
                                workspace_path=workspace_path,
                                workspace_paths=list((state or {}).get("workspace_paths") or []) or None,
                                agent_id=agent_id,
                                task_id=task_id,
                                step_order=step_order,
                                run_id=str(step_run_id or ""),
                                user_id=(int(state.get("user_id") or 0) if state else None),
                                tool_call_id=tool_call_id,
                                session_id=str(state.get("session_id") or "") if state else "",
                                agent_name=str(
                                    getattr(state.get("agent_config"), "name", "")
                                    if state else ""
                                ),
                                # C3-P2：重试门禁沿用已通过的计划/审批与实时预算/授权信号。
                                budget=budget,
                                mandate_guard=(
                                    lambda: _o()._assert_child_mandates_active(state, task_id)
                                ),
                            )
                    else:
                        result = await _o()._call_tool_handler_with_snapshot(
                            handler,
                            name=name,
                            call_args=call_args,
                            workspace_path=workspace_path,
                            workspace_paths=list((state or {}).get("workspace_paths") or []) or None,
                            agent_id=agent_id,
                            task_id=None,
                            step_order=step_order,
                            run_id=str(step_run_id or ""),
                            user_id=(int(state.get("user_id") or 0) if state else None),
                            tool_call_id=tool_call_id,
                            session_id=str(state.get("session_id") or "") if state else "",
                            agent_name=str(
                                getattr(state.get("agent_config"), "name", "")
                                if state else ""
                            ),
                            budget=budget,
                            mandate_guard=(
                                lambda: _o()._assert_child_mandates_active(state, task_id)
                            ),
                        )
                finally:
                    if delegate_token is not None:
                        from app.tools.delegate_context import reset_delegate_context  # noqa: WPS433

                        reset_delegate_context(delegate_token)
            except PathNotAllowedError:
                # 模型常写相对路径（"demo-workspace/x.txt"），解析后落在工作区外被拒。
                # 安全边界不动（仍然拒绝），但把「正确做法」回灌给模型，让它自己纠正 ——
                # 因为一个路径笔误就整条任务失败，用户拿到的信息量是零。
                messages.append(
                    ToolMessage(
                        content=(
                            f"[路径被拒绝：{call_args.get('path') or call_args.get('file_path') or ''}。"
                            f"请改用工作区内的**绝对路径**，工作区根目录是：{workspace_path or '（未设置）'}]"
                        ),
                        tool_call_id=call_id,
                    )
                )
                if trace is not None:
                    trace.append({
                        "tool": name,
                        "ok": False,
                        "elapsed_ms": 0,
                        "args": call_args,
                        "message": "路径不在工作区内，已拒绝并回灌提示",
                        "data": None,
                    })
                step_order += 1
                if state is not None:
                    await _o()._emit_task_progress(
                        state,
                        step_order=step_order,
                        total_steps=max(max_turns, step_order),
                        progress=min(90, 50 + step_order * 10),
                        step_description=f"执行工具 {name}（路径越界被拒）",
                        tool_used=name,
                    )
                if task_id is not None:
                    await _o()._report_task_step(
                        task_id=task_id,
                        run_id=step_run_id,
                        step_order=step_order,
                        description=f"执行工具 {name}（路径越界被拒）",
                        status="error",
                        tool_used=name,
                        input_params=call_args,
                        output_result="路径不在工作区内",
                        duration_ms=0,
                    )
                streak = _note_tool_failure(name, call_args)
                if streak >= 3:
                    final_text = (
                        f"工具 {name} 连续 {streak} 次因路径越界被拒，判定当前参数不可用，已停止重试。"
                        f"请改用工作区内的绝对路径（工作区根目录是：{workspace_path or '（未设置）'}）。"
                    )
                    logger.warning(
                        "工具连续失败熔断：task_id=%s tool=%s streak=%s reason=path_denied",
                        task_id, name, streak,
                    )
                    break
                continue
            logger.info(
                "ReAct 执行工具：task_id=%s tool=%s ok=%s elapsed_ms=%s args=%s",
                task_id, name, result.ok, result.elapsed_ms, _o().safe_args_for_log(call_args),
            )

            # SE 写后校验（第一批：file_write 回读）：工具自报成功不等于副作用已发生。
            # 未通过时把结果降级为失败，后续 step/trace/ledger/消息都走既有失败路径，
            # 并回灌模型“不要宣称已完成”；不新增任务状态/WS 事件/契约字段。
            verification = await _o().verify_tool_result_async(
                name,
                result.ok,
                result.message or "",
                result.data,
                call_args,
                # R-11P：exec 声明路径必须收窄到当前任务工作区，而不是仅默认 output/temp 根。
                workspace_path=workspace_path,
            )
            if verification is not None:
                if verifications is not None:
                    verifications.append(verification)
                # WB-3d：写后校验结果落 trace/verifications 时上报（不改判定）。
                await _o()._emit_verification_event(
                    task_id=task_id,
                    state=state,
                    step_order=event_step,
                    tool=name,
                    tool_call_id=tool_call_id,
                    verification=verification,
                )
                if verification.blocks_completion:
                    logger.warning(
                        "写后校验未通过：task_id=%s tool=%s status=%s reason=%s",
                        task_id, name, verification.status, verification.reason,
                    )
                    result = result.model_copy(
                        update={
                            "ok": False,
                            "message": (
                                f"{result.message or ''}；写后校验未通过（{verification.reason}）。"
                                "副作用未确认，请不要宣称已完成。"
                            ),
                        }
                    )

            # P1.2：只读成功才登记；校验失败已把 result.ok 置 false，不会登记为可复用。
            if (
                name in _o().READONLY_BATCH_TOOLS
                and result.ok
                and getattr(_o().settings, "react_readonly_result_cache_enabled", False)
            ):
                readonly_success_keys.add((name, _o()._tool_args_hash(call_args)))

            # 真实工具轨迹：工作简报的证据链只从这里来，不另行编造
            if trace is not None:
                raw_data = result.data if isinstance(result.data, dict) else None
                slim = None
                if raw_data is not None:
                    slim = {k: raw_data.get(k) for k in ("path", "size", "file_name", "count") if k in raw_data}
                trace.append({
                    "tool": name,
                    "ok": bool(result.ok),
                    "elapsed_ms": result.elapsed_ms,
                    "args": call_args,
                    # P1-5：工作简报证据链也会入库/进前端，消息体同样脱敏
                    "message": scrub_secrets((result.message or "")[:400]),
                    "data": slim,
                })

            # 产物成功后回调 Java 落 outputs 表（P1落地设计 §4.3；best-effort）。
            # 补齐 file_write / office 写工具 → outputs 链路：工具只返回落库所需信息，
            # 落库由本层负责；D1-2 追加 lineage（run_id/step_order/source_tool），旧路径不传即 NULL。
            if (
                name in ("file_write", "office_docx_write", "office_xlsx_write")
                and result.ok
                and state is not None
                and state.get("user_id")
                and isinstance(result.data, dict)
                and result.data.get("path")
            ):
                output_data = result.data
                await _o()._report_output(
                    user_id=int(state["user_id"]),
                    agent_id=agent_id or state.get("agent_id"),
                    file_path=str(output_data.get("path") or ""),
                    file_size=output_data.get("size"),
                    task_id=task_id,
                    run_id=str(state.get("run_id") or "").strip() or None,
                    step_order=event_step,
                    source_tool=name,
                )

            step_order += 1
            if name in readonly_counted_tools:
                readonly_calls_count += 1
            step_type = _o()._derive_step_type(name)
            step_tags = _o()._derive_step_tags(name, call_args)
            step_description = _tool_step_description(name, turn_intent)
            step_output = _step_output_result(name, result)
            if state is not None:
                await _o()._emit_task_progress(
                    state,
                    step_order=step_order,
                    total_steps=max(max_turns, step_order),
                    progress=min(90, 50 + step_order * 10),
                    step_description=step_description,
                    tool_used=name,
                    step_type=step_type,
                    tags=step_tags or None,
                )
            if task_id is not None:
                await _o()._report_task_step(
                    task_id=task_id,
                    run_id=step_run_id,
                    step_order=step_order,
                    description=step_description,
                    status="done" if result.ok else "error",
                    step_type=step_type,
                    tool_used=name,
                    tags=step_tags or None,
                    input_params=call_args,
                    output_result=step_output,
                    duration_ms=result.elapsed_ms,
                )

            # R-02 执行对账：按 tool 匹配下一个 pending 计划步 → done/failed；
            # 未匹配 → extra。每次变化都尽力同步 Java ``task_plan_steps``。
            if plan_progress is not None:
                changed = _o()._reconcile_plan_step(
                    plan_progress,
                    tool=name,
                    ok=bool(result.ok),
                    evidence_step_order=step_order,
                )
                if changed is not None:
                    await _o()._report_plan_progress(task_id, step_run_id, plan_progress)

            # P6/A1：折叠丢中段、滑出丢整条，所以【先把未折叠原文交给 Java 入账】再折叠。
            # 没有 call_id 就放弃入账：它是唯一键第四维，缺了无法稳定区分同一 step_order 下
            # 的并行/重放调用，宁缺勿错（脚注会如实写「未入账」）。
            full_text = _o()._tool_result_to_content(result)
            # P1-5：入账/回调用脱敏文本；喂给模型的 ToolMessage 仍用 full_text（原文）。
            ledger_text = scrub_secrets(full_text)
            ledger_id: Optional[int] = None
            if task_id is not None and call_id and _o()._should_ledger_tool_result(full_text):
                ledger_id = await _o()._report_tool_result(
                    task_id=task_id,
                    run_id=(state or {}).get("run_id"),
                    step_order=step_order,
                    tool=name,
                    tool_call_id=str(call_id),
                    status="done" if result.ok else "error",
                    content=ledger_text,
                    message=result.message,
                    source_truncated=result.truncated,
                    duration_ms=result.elapsed_ms,
                )

            messages.append(
                ToolMessage(
                    content=_o()._tool_message_content(
                        result,
                        call_args=call_args,
                        step_order=step_order,
                        full_text=full_text,
                        ledger_id=ledger_id,
                    ),
                    tool_call_id=call_id,
                    name=name,
                )
            )

            # R-01：同 (tool, args) 连续失败熔断；成功一次即清零。
            if result.ok:
                failure_streak_key = None
                failure_streak_count = 0
            else:
                streak = _note_tool_failure(name, call_args)
                if streak >= 3:
                    final_text = (
                        f"工具 {name} 连续 {streak} 次执行失败（最近原因：{result.message or '未知原因'}），"
                        "判定该工具当前不可用，已停止继续调用。"
                        "请检查参数/环境后重试，或改用其它方式完成剩余步骤。"
                    )
                    logger.warning(
                        "工具连续失败熔断：task_id=%s tool=%s streak=%s",
                        task_id, name, streak,
                    )
                    break
        if final_text is not None:
            break
        if readonly_limit_reached:
            break

    if final_text is None:
        # 达到 max_turns 或只读工具上限仍有工具调用：强制收口，避免死循环/成本失控
        limit_message = (
            f"已达到本任务只读工具调用上限（{readonly_limit} 次），"
            "请基于已有信息直接给出最终回复，不要再调用工具。"
            if readonly_limit_reached
            else "已达到工具调用轮数上限，请基于以上已知信息直接给出最终回复。"
        )
        logger.warning(
            "ReAct 循环达到上限（max_turns=%s readonly_reached=%s task_id=%s），强制汇总",
            max_turns, readonly_limit_reached, task_id,
        )
        messages.append(HumanMessage(content=limit_message))
        summary_started = _o().time.perf_counter()
        summary = await _o().ainvoke_with_retry(
            model, messages, operation_name="强制汇总"
        )
        await _record_reasoning(
            _reasoning_text_from_ai(summary, fallback_to_content=False), summary_started
        )
        final_text = _message_text(getattr(summary, "content", ""))

    return final_text or ""


def _select_enabled_skill_specs(
    agent_config: _o().AgentConfig,
    registry: Any,
    tool_allowlist: Optional[Sequence[str]] = None,
    *,
    strict: bool = False,
    include_delegate: bool = False,
    include_mcp: bool = False,
) -> list[Any]:
    """取本次可绑定的工具集：``agent_config.tools`` ∩ ``registry.list_enabled()``。

    执行前用 ``registry.assert_invokable`` 逐个过滤（被门禁拦截的技能剔除并记日志）。

    WB-8（D7 只收紧）：``tool_allowlist`` 非空时再取交集——delegate 子 run 的有效工具 =
    父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist；为空/None 时保持既有行为（supervisor 不变）。

    WB-10：``strict=True``（delegate 子 run）时空 allowlist 表示**无任何有效工具**
    （fail-closed），不得退化为「不额外收紧」。

    WB-2b：``include_mcp=True``（``ag_mcp_enabled`` 开启）时把已登记进 registry 的
    MCP 工具追加进本次工具集（MCP 工具不在 Agent 技能表里）；allowlist 规则同上，
    子 run 仍需显式列入 allowlist 才可用（只收紧，不扩权）。
    """
    enabled = {spec.code for spec in registry.list_enabled()}
    allow = {code for code in (tool_allowlist or []) if isinstance(code, str) and code.strip()}
    selected: list[Any] = []
    seen: set[str] = set()
    for tool in agent_config.tools:
        code = tool.tool_code
        if code in seen or code not in enabled:
            continue
        if strict:
            if code not in allow:
                continue
        elif allow and code not in allow:
            continue
        seen.add(code)
        try:
            selected.append(registry.assert_invokable(code))
        except _o().ApiError:
            logger.warning("技能 %s 未通过工具门禁，已从本次工具集剔除", code)
    # WB-8：delegate 是管理类工具，不在 Agent 技能表里；启用 flag 时只给
    # 非 delegate 子 run 的顶层父任务追加（子 run strict/深度由工具自身再拒绝）。
    if include_delegate and not strict and "delegate" not in seen and "delegate" in enabled:
        try:
            selected.append(registry.assert_invokable("delegate"))
        except _o().ApiError:
            logger.warning("delegate 未通过工具门禁，已跳过")
    # WB-2b：MCP 工具同样不在 Agent 技能表里；flag 开启时追加。
    if include_mcp:
        for code in sorted(enabled):
            if not _o()._is_mcp_tool(code) or code in seen:
                continue
            if strict:
                if code not in allow:
                    continue
            elif allow and code not in allow:
                continue
            try:
                selected.append(registry.assert_invokable(code))
                seen.add(code)
            except _o().ApiError:
                logger.warning("MCP 工具 %s 未通过工具门禁，已跳过", code)
    return selected


def _message_text(content: Any) -> str:
    """把 LLM 返回的 content（str 或结构化块列表）归一为纯文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "".join(parts)
    return str(content or "")


def _reasoning_text_from_ai(ai: Any, *, fallback_to_content: bool = True) -> str:
    """提取本轮可展示的思考/意图文本。

    优先使用推理模型单独的 reasoning_content；``fallback_to_content=True`` 时
    回退到模型在工具调用前输出的意图说明（最终回答轮应传 False，避免把答案
    当思考重复展示）。不做二次 LLM 摘要，避免额外成本与编造。
    """
    extra = getattr(ai, "additional_kwargs", None)
    if isinstance(extra, dict):
        for key in ("reasoning_content", "reasoning"):
            value = extra.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    if not fallback_to_content:
        return ""
    return _message_text(getattr(ai, "content", "")).strip()


def _reasoning_summary(text: str, limit: int = 80) -> str:
    """一行摘要：取第一段非空文本，去掉常见 Markdown 前缀并限长。"""
    for raw in str(text or "").splitlines():
        line = raw.strip().lstrip("#>-* ").strip()
        if line:
            return line if len(line) <= limit else line[:limit].rstrip() + "…"
    return ""


#: 执行类工具（步骤输出落 task_steps.output_result 时拼出真实终端输出，供执行树命令块展示）
_EXEC_STEP_TOOLS = frozenset({"shell_exec", "code_exec"})
#: task_steps.output_result 单步展示上限（超出截断并显式标注）
_STEP_OUTPUT_MAX_CHARS = 8000


def _step_output_result(name: str, result: Any) -> str:
    """生成落 task_steps.output_result 的展示文本。

    普通工具保持既有 ``result.message``；shell_exec/code_exec 额外拼上真实
    stdout/stderr（失败时先带失败原因），让执行树能像终端一样展示命令与输出。
    """
    message = str(getattr(result, "message", "") or "")
    if name not in _EXEC_STEP_TOOLS:
        return message
    data = getattr(result, "data", None)
    if not isinstance(data, Mapping):
        return message
    stdout = str(data.get("stdout") or "").strip()
    stderr = str(data.get("stderr") or "").strip()
    parts: list[str] = []
    if not getattr(result, "ok", False) and message:
        parts.append(message)
    if stdout:
        parts.append(stdout)
    if stderr:
        parts.append(stderr)
    body = "\n".join(parts)
    if not body:
        return message
    if len(body) > _STEP_OUTPUT_MAX_CHARS:
        body = body[:_STEP_OUTPUT_MAX_CHARS].rstrip() + "\n…（输出已截断）"
    return body


def _tool_step_description(name: str, turn_intent: str) -> str:
    """工具步骤描述：执行类工具优先用模型本轮意图，其余保持「执行工具 <name>」。"""
    if name in _EXEC_STEP_TOOLS and turn_intent:
        return turn_intent[:80]
    return f"执行工具 {name}"


def _compute_prefix_hash(system_text: str, tool_schemas: Sequence[Any]) -> Optional[str]:
    """计算请求稳定前缀（system + 工具 schema）的 SHA-256，供缓存 A/B。

    只做哈希，不改 prompt/工具；dynamic 的 workspace/记忆/计划若进入 system，
    会让 hash 随任务变化 —— P3 重排后再追求跨任务稳定。空前缀返回 None。
    """
    try:
        system = str(system_text or "")
        tools = list(tool_schemas or [])
        if not system and not tools:
            return None
        material = json.dumps(
            {"system": system, "tools": tools},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()
    except Exception:  # noqa: BLE001 - 哈希失败不阻断调用/上报
        return None


async def _report_llm_usage_from_message(
    ai: Any,
    *,
    fallback_model: Optional[str] = None,
    task_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    duration_ms: Optional[int] = None,
    run_id: Optional[str] = None,
    prefix_hash: Optional[str] = None,
) -> None:
    """把一次 LLM 调用的 token 用量回调给 Java（写 ``llm_usage``）。

    <p><b>为什么必须区分 is_estimated</b>：部分模型/网关不返回 ``usage_metadata``。
    此时 token 数只能是 ``None``，并标 ``is_estimated=True`` —— 把未知当实测，
    成本看板会给出一个看起来精确、实际编造的数字。</p>

    <p>R-07P 尾项：``run_id`` 与 ``usage_metadata`` 一并交给 ``report_usage``
    （cache 读数由它解析；缺 run_id 只 WARN，不伪造）。</p>

    <p>best-effort：用量上报失败不影响任务本身。</p>
    """
    try:
        from app.schemas.callback import CallbackUsageRequest
        from app.services.java_callback import get_java_callback_client

        usage = getattr(ai, "usage_metadata", None) or {}
        meta = getattr(ai, "response_metadata", None) or {}
        model_name = str(
            meta.get("model_name") or meta.get("model") or fallback_model or "unknown"
        )
        input_tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
        output_tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
        estimated = input_tokens is None or output_tokens is None
        run_id_value = str(run_id or "").strip() or None
        if run_id_value is None and task_id is not None:
            # 不拿 task_id 冒充 run_id：缺 run 归属宁可不写，WARN 提示上游补。
            logger.warning("llm_usage 回调缺少 run_id（task_id=%s），按 null 上报，不伪造", task_id)

        payload = CallbackUsageRequest(
            # 每次调用天然唯一：不设幂等键，否则同一任务的多次调用会被去重成一条
            request_id=None,
            user_id=user_id,
            agent_id=agent_id,
            task_id=task_id,
            run_id=run_id_value,
            prefix_hash=prefix_hash,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            llm_calls=1,
            success=True,
            is_estimated=estimated,
            duration_ms=duration_ms,
        )
        await get_java_callback_client().report_usage(
            payload, run_id=run_id_value, usage_metadata=usage
        )
        return input_tokens, output_tokens
    except Exception:  # noqa: BLE001 - 用量上报 best-effort
        logger.debug(
            "回调 llm_usage 失败（task_id=%s model=%s）", task_id, fallback_model
        )
        return None

