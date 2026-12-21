"""恢复边界：检查点/thread、任务运行与续跑、暂停/停止/控制、输入与计划决策、ctx 面包屑。

从 ``orchestrator.py`` 拆出。检查点单例、运行态表与事件发射仍保存在 orchestrator，
本模块通过 ``_facade()`` / ``_o()`` 延迟读写，确保既有 monkeypatch 接缝继续生效。
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Optional

if TYPE_CHECKING:
    from app.core.orchestrator import TaskRunContext

logger = logging.getLogger("app.core.orchestrator")


def _facade() -> Any:
    """延迟取 orchestrator 模块（避免模块加载期循环导入）。"""
    from app.core import orchestrator as _orch

    return _orch


def _o() -> Any:
    """拆分后生成代码的统一 facade 别名。"""
    return _facade()


async def _emit_semantic_event_via_facade(*args: Any, **kwargs: Any) -> Any:
    return await _facade()._emit_semantic_event(*args, **kwargs)


def _parse_plan_resume(decision: Any) -> tuple[str, Optional[Mapping[str, Any]]]:
    """解析 ``interrupt`` 续跑值 → ``(decision, payload)``。

    兼容：
      - 新结构 ``{"decision": "approve|reject|edit|revise", ...}``；
      - 旧结构 ``{"confirmed": bool}``（false → reject）；
      - 旧默认：dict 无 decision/confirmed 或标量真值 → approve（保持 P1 兼容）。
    """
    if isinstance(decision, Mapping):
        raw = str(decision.get("decision") or "").strip().lower()
        if raw in _facade().PLAN_DECISION_VALUES:
            return raw, decision
        if "confirmed" in decision:
            return ("approve" if bool(decision.get("confirmed")) else "reject"), decision
        return "approve", decision
    if decision is None:
        return "approve", None
    return ("approve" if bool(decision) else "reject"), None


def _checkpoint_db_path() -> Path:
    """检查点数据库路径（默认 ``ai-python/data/checkpoints.sqlite``，可用环境变量覆盖）。"""
    raw = os.getenv("VERBOT_CHECKPOINT_DB")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[2] / "data" / "checkpoints.sqlite"


def _legacy_task_thread_id(
    *,
    session_id: Optional[str],
    user_id: int,
    agent_id: int,
    task_id: Optional[int],
    worker: bool = False,
) -> str:
    """**合并前的旧规则**（session 级）拼 ``thread_id``。

    只用于读取 R-07 之前写入的 checkpoint（旧面包屑没有 ``thread_id`` 字段时回退一次），
    不得用于新写：同 session 的两个任务共享 checkpoint 正是 A2-13 的根因。
    """
    if session_id:
        return f"{session_id}:{task_id}" if worker else session_id
    base = f"legacy:{user_id}:{agent_id}"
    if task_id is not None:
        base = f"{base}:{task_id}"
    return f"{base}:worker" if worker else base


def _task_thread_id(
    *,
    session_id: Optional[str],
    user_id: int,
    agent_id: int,
    task_id: Optional[int],
    worker: bool = False,
    legacy_thread_id: Optional[str] = None,
) -> str:
    """按 R-07 / Harness Phase 0 的任务级规则拼 LangGraph ``thread_id``。

    - 有任务 ID：主图 ``task:{task_id}``，worker ``task:{task_id}:worker``；
      同 session 的两个新任务不再共享 checkpoint（audit A2-13）。
    - ``task_id`` 缺失（旧调用/测试）：退回旧规则（与合并前完全一致），
      主图 ``session_id`` / ``legacy:{user_id}:{agent_id}:{task_id}``，
      worker 追加 ``:worker``。
    - ``legacy_thread_id``：**仅旧 checkpoint 恢复**时传入（面包屑里记录的挂起 thread），
      原样复用一次；续跑到终态后新任务重新按 ``task:{task_id}`` 规则，不沿用。
    """
    if legacy_thread_id:
        return legacy_thread_id
    if task_id is not None:
        return f"task:{task_id}:worker" if worker else f"task:{task_id}"
    return _legacy_task_thread_id(
        session_id=session_id, user_id=user_id, agent_id=agent_id, task_id=None, worker=worker
    )


def _worker_thread_id(
    user_id: int,
    agent_id: int,
    task_id: Optional[int] = None,
    *,
    session_id: Optional[str] = None,
) -> str:
    """worker 子图的 ``thread_id``（多 worker 并行时按子任务隔离 checkpoint）。

    - 有任务 ID：``task:{task_id}:worker``（不再带 session，避免同会话子任务串扰）；
    - ``task_id`` 缺失：旧规则兜底（``{session_id}:{task_id}:worker`` 或 legacy）。
    """
    return _task_thread_id(
        session_id=session_id,
        user_id=user_id,
        agent_id=agent_id,
        task_id=task_id,
        worker=True,
    )


async def _delete_task_thread_checkpoints(ctx: TaskRunContext) -> None:
    """删除某任务的主图 / worker 两条 thread 的 checkpoint（终态 best-effort，幂等）。"""
    thread_ids = [
        _task_thread_id(
            session_id=ctx.session_id,
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            task_id=ctx.task_id,
            legacy_thread_id=ctx.legacy_thread_id or None,
        ),
        _task_thread_id(
            session_id=ctx.session_id,
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            task_id=ctx.task_id,
            worker=True,
            legacy_thread_id=ctx.legacy_thread_id or None,
        ),
    ]
    for thread_id in dict.fromkeys(thread_ids):
        await _delete_thread_checkpoint(thread_id)


async def _resolve_checkpoint_id(
    graph: Any, config: Mapping[str, Any]
) -> Optional[str]:
    """读 LangGraph checkpoint_id（AG-6 D8：可得则写，不可得按稳定 key 兜底）。

    只做只读探测；任何异常都返回 ``None``，不得影响挂起/续跑语义。
    """
    try:
        snapshot = await graph.aget_state(config)
    except Exception as exc:  # noqa: BLE001 - 探测失败按不可得处理
        logger.debug("读取 checkpoint_id 失败（按 D8 稳定 key 兜底）：%s", type(exc).__name__)
        return None
    try:
        configurable = (getattr(snapshot, "config", None) or {}).get("configurable") or {}
        checkpoint_id = configurable.get("checkpoint_id")
    except Exception:  # noqa: BLE001
        return None
    return str(checkpoint_id) if checkpoint_id else None


async def _emit_checkpoint_saved(
    *,
    ctx: TaskRunContext,
    graph: Any,
    config: Mapping[str, Any],
    thread_id: str,
    node: str,
    seq_hint: str,
) -> None:
    """``checkpoint_saved``：只在 interrupt 挂起时记（AG-6 D8，不按 super-step）。"""
    checkpoint_id = await _resolve_checkpoint_id(graph, config)
    fallback = f"task-{ctx.task_id}-{seq_hint}"
    key_part = checkpoint_id or fallback
    payload: dict[str, Any] = {
        "thread_id": thread_id,
        "node": node,
        "interrupted": True,
    }
    if checkpoint_id:
        payload["checkpoint_id"] = checkpoint_id
    else:
        payload["seq_hint"] = fallback
    await _emit_semantic_event_via_facade(
        "checkpoint_saved",
        task_id=ctx.task_id,
        run_id=ctx.run_id,
        semantic_key=f"checkpoint:{thread_id}:{key_part}:saved",
        payload=payload,
        correlation_id=ctx.run_id or None,
    )


async def _emit_checkpoint_resumed(
    *,
    ctx: TaskRunContext,
    graph: Any,
    config: Mapping[str, Any],
    thread_id: str,
    resume_kind: str,
    seq_hint: str,
) -> None:
    """``checkpoint_resumed``：只在 ``Command(resume=...)`` 中断恢复时记（D8）。"""
    checkpoint_id = await _resolve_checkpoint_id(graph, config)
    fallback = f"task-{ctx.task_id}-{seq_hint}"
    key_part = checkpoint_id or fallback
    payload: dict[str, Any] = {
        "thread_id": thread_id,
        "resume_kind": resume_kind,
    }
    if checkpoint_id:
        payload["checkpoint_id"] = checkpoint_id
    else:
        payload["seq_hint"] = fallback
    await _emit_semantic_event_via_facade(
        "checkpoint_resumed",
        task_id=ctx.task_id,
        run_id=ctx.run_id,
        semantic_key=f"checkpoint:{thread_id}:{key_part}:resumed",
        payload=payload,
        correlation_id=ctx.run_id or None,
    )


def _resume_kind_and_hint(decision: Any) -> tuple[str, str]:
    """resume 类型 + 稳定 seq_hint（clarify token 只取哈希，不存可重放 token）。"""
    if isinstance(decision, Mapping) and decision.get("kind") == "run_resume":
        return "run_resume", "pause"
    if isinstance(decision, Mapping) and decision.get("resumeToken"):
        token = str(decision.get("resumeToken") or "")
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
        return "clarify", f"clarify-{digest}"
    return "plan_confirmation", "plan"


def _get_durable_checkpointer() -> Any:
    """取落盘检查点后端（懒加载单例，单例存放于 orchestrator facade）。"""
    orch = _facade()
    if orch._checkpointer_singleton is None:
        from langgraph.checkpoint.sqlite import SqliteSaver

        class _ThreadedSqliteSaverImpl(SqliteSaver):
            """同步 SqliteSaver 的异步外壳（见原 _get_durable_checkpointer 注释）。"""

            async def aget_tuple(self, config: Any) -> Any:
                return await asyncio.to_thread(self.get_tuple, config)

            async def alist(self, config: Any, **kwargs: Any) -> Any:
                rows = await asyncio.to_thread(lambda: list(self.list(config, **kwargs)))
                for row in rows:
                    yield row

            async def aput(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
                return await asyncio.to_thread(
                    self.put, config, checkpoint, metadata, new_versions
                )

            async def aput_writes(
                self, config: Any, writes: Any, task_id: str, task_path: str = ""
            ) -> None:
                await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

            async def adelete_thread(self, thread_id: str) -> None:
                await asyncio.to_thread(self.delete_thread, thread_id)

        path = _checkpoint_db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), check_same_thread=False)
        orch._checkpointer_singleton = _ThreadedSqliteSaverImpl(conn)
        logger.info("检查点已落盘：%s（Python 重启后可续跑 plan 任务）", path)
    return orch._checkpointer_singleton


async def _delete_thread_checkpoint(thread_id: str) -> None:
    """best-effort 删除单个 ``thread_id`` 的 LangGraph checkpoint（R-10P）。

    只在任务**终态**（done/error/cancelled）调用；挂起（waiting_input/clarify）不删，
    否则续跑会丢挂起点。检查点后端未初始化时直接跳过（不为了删除而创建 sqlite）。
    """
    if not thread_id:
        return
    checkpointer = _facade()._checkpointer_singleton
    if checkpointer is None:
        return
    try:
        deleter = getattr(checkpointer, "adelete_thread", None) or getattr(
            checkpointer, "delete_thread", None
        )
        if deleter is None:
            return
        result = deleter(thread_id)
        if inspect.isawaitable(result):
            await result
    except Exception as exc:  # noqa: BLE001 - 清理失败不改变任务终态
        logger.debug(
            "删除任务 checkpoint 失败（thread_id=%s）：%s", thread_id, type(exc).__name__
        )


def close_checkpointer_singleton() -> None:
    """关闭并清空落盘检查点单例（供 ``_reset_task_graph`` 调用）。"""
    orch = _facade()
    checkpointer = orch._checkpointer_singleton
    if checkpointer is None:
        return
    try:
        checkpointer.conn.close()
    except Exception:  # noqa: BLE001 - 关闭失败不影响重置
        logger.debug("关闭检查点连接失败", exc_info=True)
    orch._checkpointer_singleton = None

# ---- 恢复/续跑边界（从 orchestrator.py 拆出） ----


async def _run_task_graph(ctx: _o().TaskRunContext) -> None:
    """运行 LangGraph 任务图，异常时置 Agent 状态为 error 并发通知。

    P2/T21：改用**共享图单例**（``_get_task_graph``），使 plan 模式的 ``interrupt``
    可在同一 ``thread_id`` 上被 ``Command(resume=...)`` 续跑；并支持被 ``stop_task``
    **真正中断**（``asyncio.Task.cancel()`` → 本协程抛 ``CancelledError``）。
    """
    # 每次执行重新收集授权：任务级"允许此类"不跨任务继承
    _o()._task_permission_grants.pop(ctx.task_id, None)

    initial_state: _o().TaskGraphState = {
        "task_id": ctx.task_id,
        "agent_id": ctx.agent_id,
        "user_id": ctx.user_id,
        "session_id": ctx.session_id,
        "run_id": ctx.run_id,
        "command_mode": ctx.command_mode,
        "agent_config": ctx.agent_config,
        "input_text": ctx.input_text,
        "workspace_path": ctx.workspace_path,
        "workspace_paths": list(getattr(ctx, "workspace_paths", None) or [ctx.workspace_path]),
        "conversation_history": [],
        # 私有短期记忆（D43）：会话内跨任务的上下文；读取失败降级为空列表
        "short_term_context": await _o()._load_short_term_context(
            ctx.user_id,
            ctx.agent_id,
            ctx.workspace_path or ctx.agent_config.workspace_path,
            session_id=ctx.session_id,
        ),
        "final_output": "",
        "token_budget": ctx.token_budget,
        # WB-15 C1：团队通道成员权限模式/审批归属（旧路径为空/None，行为不变）
        "permission_mode": str(ctx.permission_mode or ""),
        "approval_task_id": ctx.approval_task_id,
        # R-10P：父任务关系（仅 delegate/团队子任务非空；旧路径 None）
        "parent_task_id": ctx.parent_task_id,
        # V2-A1：Mandate 策略版本随图状态走，审批时与 Java/tool/args_hash 一起绑定。
        "mandate_policy_version": str(ctx.mandate_policy_version or ""),
        "tokens_used": 0,
        "budget_warned": False,
        "budget_exceeded": False,
        "error": None,
        # SE-6B：判据默认空 = 不启用澄清（节点直通）；业务判据经 CLARIFY_CRITERIA_JSON 注入。
        "clarify_criteria": _o()._load_clarify_criteria(),
        "clarify_draft": {
            "target": ctx.input_text,
            "workspace_path": ctx.workspace_path or "",
        },
        # LA-1：重试次数与召回记忆 ID（LangGraph 未声明字段会被丢弃）
        "retry_count": int(getattr(ctx, "retry_count", 0) or 0),
        "memory_recall_ids": [],
    }

    # P5/V2：启动图前拉起 run 心跳；plan 挂起期间 ctx 保留，心跳任务不得随之结束。
    _o()._start_run_heartbeat(ctx)

    # 2026-12-16（P1-3）：任务级并发闸门 + 墙钟超时。
    # 信号量只包住图执行（排队等待不算任务耗时）；超时按 error 收口，可调高后重试。
    timeout_s = max(0, int(getattr(_o().settings, "agent_task_timeout_seconds", 0) or 0))

    try:
        graph = _o()._get_task_graph()
        # thread_id 按 R-07 / Harness Phase 0：主图 = ``task:{task_id}``（任务级隔离），
        # task_id 缺失才回退旧 session 规则。plan 模式在此 thread 上被 interrupt 挂起，
        # 续跑须复用同一 thread_id（见 ``_resume_task_graph``）。
        config = {
            "configurable": {
                "thread_id": _o()._task_thread_id(
                    session_id=ctx.session_id,
                    user_id=ctx.user_id,
                    agent_id=ctx.agent_id,
                    task_id=ctx.task_id,
                )
            }
        }
        async with _o()._get_task_semaphore():
            graph_call = graph.ainvoke(initial_state, config=config)
            if timeout_s > 0:
                result = await asyncio.wait_for(graph_call, timeout=timeout_s)
            else:
                result = await graph_call
        if isinstance(result, dict):
            if "__interrupt__" in result and _is_pause_interrupt(
                    _first_interrupt_value(result)):
                interrupt_payload = _first_interrupt_value(result) or {}
                ctx.paused = True
                ctx.waiting_confirmation = False
                ctx.waiting_clarify = False
                await _o()._emit_checkpoint_saved(
                    ctx=ctx,
                    graph=graph,
                    config=config,
                    thread_id=str(config["configurable"]["thread_id"]),
                    node="pause_gate",
                    seq_hint=f"pause-{int((interrupt_payload or {}).get('step_order') or 0)}",
                )
                await _o()._remember_ctx_breadcrumb(ctx)
                await _o()._report_task_paused(ctx)
                logger.info("任务已安全暂停：task_id=%s", ctx.task_id)
            elif "__interrupt__" in result and _is_clarify_interrupt(_first_interrupt_value(result)):
                # WB-3d：只在 interrupt 挂起时记 checkpoint_saved（AG-6 D8，不按 super-step）。
                interrupt_payload = _first_interrupt_value(result)
                await _o()._emit_checkpoint_saved(
                    ctx=ctx,
                    graph=graph,
                    config=config,
                    thread_id=str(config["configurable"]["thread_id"]),
                    node="clarify",
                    seq_hint=(
                        f"clarify-r{int((interrupt_payload or {}).get('round') or 0)}"
                        if isinstance(interrupt_payload, Mapping)
                        else "clarify"
                    ),
                )
                # SE-6B：clarify 挂起（节点内部已置 waiting_input + 发卡/通知）；保留 ctx 供续跑。
                ctx.waiting_clarify = True
                logger.info("任务已挂起等待澄清：task_id=%s", ctx.task_id)
            elif "__interrupt__" in result:
                await _o()._emit_checkpoint_saved(
                    ctx=ctx,
                    graph=graph,
                    config=config,
                    thread_id=str(config["configurable"]["thread_id"]),
                    node="await_confirmation",
                    seq_hint="plan",
                )
                # plan 模式：图已挂起在 await_confirmation，等 submit_user_input 续跑。
                await _o()._park_for_plan_confirmation(ctx, result)
            else:
                # 回写图末态到运行上下文（此前丢弃返回值，导致 ctx.final_output 恒为空）。
                ctx.final_output = result.get("final_output") or ""
                ctx.error = result.get("error")
    except asyncio.CancelledError:
        # P2/T21：被 stop_task/stop_agent 真正中断（非异常，需向上传播以完成取消语义）。
        ctx.cancelled = True
        logger.info("任务图已被取消：task_id=%s", ctx.task_id)
        await _mark_task_cancelled(ctx)
        raise
    except asyncio.TimeoutError:
        # P1-3：单任务墙钟超时（默认 900s）。与普通异常区分文案，便于用户调高后重试。
        timeout_message = f"任务执行超时（上限 {timeout_s} 秒），已中止；可调高预算/超时后重试"
        ctx.error = timeout_message
        logger.error("任务图执行超时：task_id=%s timeout=%ss", ctx.task_id, timeout_s)
        await _o()._handle_task_error(ctx, TimeoutError(timeout_message))
    except Exception as exc:  # noqa: BLE001 - 任意异常都置 Agent 状态为 error，不外抛
        ctx.error = str(exc)
        logger.exception("任务图执行异常：task_id=%s", ctx.task_id)
        await _o()._handle_task_error(ctx, exc)
    finally:
        _o()._task_handles.pop(ctx.task_id, None)
        # 释放运行上下文：否则 goal 模式任务「跑完却滞留」在 ``_running_tasks``——
        # 既不从列表消失，也会让同 task_id 重投被误判「已在运行中」(40001)。
        # plan 模式图挂起在 interrupt、等用户确认，须保留 ctx 供
        # ``submit_user_input`` → ``_resume_task_graph``（其自身 finally 负责释放）。
        # 心跳同理：挂起期间保留，ctx 真正释放时才取消。
        if not ctx.waiting_confirmation and not ctx.waiting_clarify and not ctx.paused:
            from app.core import steer  # noqa: WPS433

            # SE-7B：run 结束 → 未注入项降级（不自动重发）+ 清计数（幂等）。
            await steer.end_run(ctx.task_id)
            _o()._stop_run_heartbeat(ctx.task_id)
            _o()._running_tasks.pop(ctx.task_id, None)
            await _o()._release_task_claim(ctx.task_id)
            # V3-P：ctx 释放即清撤销标记，避免泄漏到后续同 id 任务。
            _o()._revoked_mandates.pop(ctx.task_id, None)
            # V2-A1：审批挂起/已决记录随任务上下文释放清理（幂等）。
            _o()._purge_pending_permissions(ctx.task_id)
            # R-07：done 是终态，面包屑不得残留（否则重启后仍被当作可续跑任务）。
            await _o()._clear_ctx_breadcrumb(ctx.task_id)
            # R-10P：done 终态 best-effort 删除该任务 thread checkpoint（挂起分支不执行）。
            await _o()._delete_task_thread_checkpoints(ctx)
            _o()._task_parent_links.pop(ctx.task_id, None)
            _o()._cleanup_task_temp(ctx.task_id)


async def _park_for_plan_confirmation(ctx: _o().TaskRunContext, result: Mapping[str, Any]) -> None:
    """plan 模式 interrupt 的统一处置：保留 ctx、置 waiting_input、通知 + 播报。"""
    ctx.waiting_confirmation = True
    ctx.confirmed_plan_steps = list(result.get("plan_steps") or [])
    # R-02：hash/version/重规划次数回写 ctx（供 /plan-decision 幂等响应与 revise 守卫）；
    # 图内 state 仍是真源，这里只是挂起时的运行上下文快照。
    ctx.plan_hash = result.get("plan_hash") or _o()._safe_plan_hash(ctx.confirmed_plan_steps)
    ctx.plan_version = int(result.get("plan_version") or 0)
    ctx.plan_revision = int(result.get("plan_revision") or 0)
    ctx.plan_instruction = str(result.get("plan_instruction") or "")
    logger.info(
        "任务已挂起等待用户确认（interrupt）：task_id=%s hash=%s version=%s revision=%s",
        ctx.task_id,
        (ctx.plan_hash or "-")[:12],
        ctx.plan_version,
        ctx.plan_revision,
    )
    # 面包屑同步计划快照（进程重启后仍能按同一版本/上限续跑）。
    await _o()._remember_ctx_breadcrumb(ctx)
    # 回调 Java 置 tasks.status = waiting_input：
    # 此前只更新了 Agent 状态（Redis + WS），Java 侧任务仍停在 executing，
    # 导致前端「进行中」分组永远挂着、输入条也不走「回复」分支。
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            task_id=ctx.task_id,
            status="waiting_input",
            run_id=ctx.run_id,
        )
    except Exception:  # noqa: BLE001 - 回调失败不阻断挂起语义
        logger.warning("plan 挂起状态回调 Java 失败：task_id=%s", ctx.task_id)
    # P5/V6：挂起等确认是「待你处理」的关键通知，quiet=0。
    # 与 task_done / agent_error 一样走 effect 队列的 10 分钟去重。
    try:
        await _o()._emit_persistent_notify(
            {"task_id": ctx.task_id, "user_id": ctx.user_id},
            key_suffix="waiting_input",
            event=_o().build_notification(
                notification_type="waiting_input",
                agent_id=ctx.agent_id,
                agent_name=ctx.agent_config.name,
                title="任务等待你的确认",
                content="计划已生成，请查看后回复确认",
                priority="high",
            ),
            quiet=False,
        )
    except Exception:  # noqa: BLE001 - 通知失败不阻断挂起语义
        logger.warning("plan 挂起通知发送失败：task_id=%s", ctx.task_id)
    # P4.5 / T44-R1：挂起也播报一句，避免用户以为任务没反应。
    # 文案取「可读的一句话」，不塞原始 interrupt 载荷。
    try:
        await _o()._emit_tts_request_for(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            session_id=ctx.session_id,
            text="任务需要你的确认，请查看计划后回复",
            scene="waiting_input",
        )
    except Exception:  # noqa: BLE001 - 播报失败不阻断挂起语义
        logger.warning("plan 挂起播报失败：task_id=%s", ctx.task_id)


async def _report_task_paused(ctx: _o().TaskRunContext) -> None:
    """AA-18：暂停已真正落到 checkpoint 后回调 Java（best-effort，不改变暂停事实）。"""
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            task_id=ctx.task_id,
            status="paused",
            run_id=ctx.run_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "pause 状态回调失败（task_id=%s）：%s", ctx.task_id, type(exc).__name__
        )


async def _settle_learning_for_ctx(
    ctx: _o().TaskRunContext,
    *,
    task_status: str,
    verify_passed: Optional[bool] = None,
    verify_missing: bool = True,
    user_stopped: bool = False,
) -> None:
    """LA-1：异常/取消终态的反馈结算（开关关闭零调用；失败 fail-soft）。"""
    try:
        from app.core import learning  # noqa: WPS433

        if not bool(getattr(_o().settings, "learning_feedback_enabled", False)):
            return
        user_corrected = False
        try:
            from app.core import steer  # noqa: WPS433

            user_corrected = steer.has_injected(ctx.task_id)
        except Exception:  # noqa: BLE001
            pass
        retry_count = max(0, int(getattr(ctx, "retry_count", 0) or 0))
        recalled = learning.get_recall(ctx.task_id)
        await learning.settle_terminal_feedback(
            task_id=int(ctx.task_id),
            run_id=str(ctx.run_id or ""),
            user_id=int(ctx.user_id),
            agent_id=int(ctx.agent_id),
            task_status=task_status,
            budget_exceeded=False,
            verify_passed=verify_passed,
            verify_missing=verify_missing,
            retried=retry_count > 0,
            user_corrected=user_corrected,
            user_stopped=user_stopped,
            recalled=recalled,
            attempt_no=retry_count,
        )
    except Exception as settle_exc:  # noqa: BLE001 - 学习反馈失败不得影响终态收尾
        logger.warning(
            "终态学习反馈结算失败（不阻塞收尾）：task_id=%s status=%s error=%s",
            getattr(ctx, "task_id", 0),
            task_status,
            type(settle_exc).__name__,
        )
    finally:
        try:
            from app.core import learning as _learning  # noqa: WPS433

            _learning.clear_recall(ctx.task_id)
        except Exception:  # noqa: BLE001
            pass


async def _handle_task_error(ctx: _o().TaskRunContext, exc: Exception) -> None:
    """任务执行出错：置 Agent 状态为 error + 发 notification + **回调 Java 置 task 为 error**。

    注意最后一步不可省：`persist_node` 只在成功路径执行，异常时若不做状态回调，
    Java 侧的 ``tasks.status`` 会永远停在 ``executing``（前端表现为「思考动画一直转」）。

    PET-19：同一条 ``agent_status`` 携带 ``metadata.pet_state=fail``（设计口径的「告警」）。
    """
    # WB-3d：error_raised 只存分类/长度/hash，不存 message 正文；best-effort 不掩盖原错误。
    try:
        message = str(exc) or ""
        message_digest = hashlib.sha256(message.encode("utf-8")).hexdigest()
        error_code = int(getattr(exc, "code", _o().ErrorCode.INTERNAL_ERROR) or _o().ErrorCode.INTERNAL_ERROR)
        error_class = type(exc).__name__
        await _o()._emit_semantic_event(
            "error_raised",
            task_id=ctx.task_id,
            run_id=ctx.run_id,
            semantic_key=(
                f"error:{ctx.task_id}:{ctx.run_id}:execute:{error_class}:{message_digest}"
            ),
            payload={
                "phase": "execute",
                "error_code": error_code,
                "error_class": error_class,
                "message_chars": len(message),
                "message_sha256": message_digest,
            },
            correlation_id=ctx.run_id or None,
        )
    except Exception:  # noqa: BLE001 - 证据上报不得干扰错误收尾
        logger.warning("error_raised 语义事件上报失败（不影响错误收尾）：task_id=%s", ctx.task_id)
    await _settle_learning_for_ctx(
        ctx, task_status="error", verify_passed=None, verify_missing=True, user_stopped=False
    )
    try:
        await _o()._emit_agent_status_with_pet(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_config.name,
            status="error",
            task_id=ctx.task_id,
            message=f"任务执行出错：{type(exc).__name__}",
            pet_state="fail",
        )
        # 发 notification（agent_error）
        # P5/V6：错误通知保留，并复用 effect 队列的 10 分钟同类型去重（重试链路只提醒一次）。
        event = _o().build_notification(
            notification_type="agent_error",
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_config.name,
            title="Agent 遇到错误",
            content=str(exc)[:200],
            priority="high",
        )
        await _o()._emit_persistent_notify(
            {"task_id": ctx.task_id, "user_id": ctx.user_id},
            key_suffix="agent_error",
            event=event,
            quiet=False,
        )
    except Exception:  # noqa: BLE001 - 错误处理中再出错也不能让任务卡死
        logger.exception("错误处理本身失败：task_id=%s", ctx.task_id)

    # P4.5 / T44-R1：失败也播报一句（scene=error），文案取可读失败原因并截断，
    # 不把整段 traceback 念给用户。
    try:
        await _o()._emit_tts_request_for(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            session_id=ctx.session_id,
            text=_o()._tts_error_text(exc),
            scene="error",
        )
    except Exception:  # noqa: BLE001 - 播报失败不改变「已出错」事实
        logger.warning("任务失败播报发送失败：task_id=%s", ctx.task_id)

    await _o()._run_proactive_hook(
        "on_task_finished",
        {
            "task_id": ctx.task_id,
            "run_id": ctx.run_id,
            "user_id": ctx.user_id,
            "agent_id": ctx.agent_id,
            "agent_name": ctx.agent_config.name,
            "session_id": ctx.session_id,
            "title": ctx.input_text.strip()[:80] or f"任务 {ctx.task_id}",
            "status": "error",
            "result_summary": ctx.final_output,
            "error": f"{type(exc).__name__}: {exc}"[:500],
            "completed_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    # 任务状态回调：把 task 置 error，否则 tasks.status 会停留在 executing
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            ctx.task_id,
            status="error",
            error_message=f"{type(exc).__name__}: {exc}"[:500],
            run_id=ctx.run_id,
        )
    except Exception as cb_exc:  # noqa: BLE001 - 回调失败不改变「已出错」事实
        logger.warning(
            "回调 task_status(error) 失败（task_id=%s）：%s", ctx.task_id, type(cb_exc).__name__
        )
    finally:
        from app.core import steer  # noqa: WPS433

        # SE-7B：异常收尾同属 run 释放点（幂等；未注入项降级，不自动重发）。
        await steer.end_run(ctx.task_id)
        _o()._stop_run_heartbeat(ctx.task_id)
        _o()._running_tasks.pop(ctx.task_id, None)
        await _o()._release_task_claim(ctx.task_id)
        # V3-P：任务已收尾（含撤销收尾），撤销标记不得残留。
        _o()._revoked_mandates.pop(ctx.task_id, None)
        # R-07：error 是终态，面包屑不得残留。
        await _o()._clear_ctx_breadcrumb(ctx.task_id)
        # R-10P：error 终态 best-effort 删除 checkpoint（幂等；挂起路径不会到这里）。
        await _o()._delete_task_thread_checkpoints(ctx)
        _o()._task_parent_links.pop(ctx.task_id, None)
        _o()._cleanup_task_temp(ctx.task_id)


async def _mark_task_cancelled(ctx: _o().TaskRunContext) -> None:
    """任务被取消：置 Agent 状态 + 记录日志。

    契约的 Agent 状态枚举无 ``cancelled``（idle/running/waiting_input/error/done），
    故沿用 P1 的 ``done`` + message 区分（``tasks.status`` 侧的 ``cancelled`` 由 Java 落库）。
    """
    from app.core.state import set_agent_status

    await _settle_learning_for_ctx(
        ctx, task_status="cancelled", verify_passed=None, verify_missing=True, user_stopped=True
    )
    # 取消即 ctx 释放：心跳不得残留。
    _o()._stop_run_heartbeat(ctx.task_id)
    # V3-P：任务已取消（属 ctx 释放路径），撤销标记同样清理。
    _o()._revoked_mandates.pop(ctx.task_id, None)
    # R-07：cancelled 是终态，面包屑不得残留（否则重启后仍能恢复出可续跑 ctx）。
    await _o()._clear_ctx_breadcrumb(ctx.task_id)
    _o()._cleanup_task_temp(ctx.task_id)
    # R-10P：cancelled 终态 best-effort 删除 checkpoint（挂起不删）。
    await _o()._delete_task_thread_checkpoints(ctx)
    _o()._task_parent_links.pop(ctx.task_id, None)

    try:
        await set_agent_status(
            user_id=ctx.user_id,
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_config.name,
            status="done",
            task_id=ctx.task_id,
            message="任务已停止",
        )
    except Exception as exc:  # noqa: BLE001 - 状态写入失败不影响取消语义
        logger.warning("取消任务时写 Agent 状态失败（task_id=%s）：%s", ctx.task_id, exc)

    # SE-7B：取消即 run 释放点（幂等；未注入项降级由前端在 run 结束信号后处理）。
    try:
        from app.core import steer  # noqa: WPS433

        await steer.end_run(ctx.task_id)
    except Exception as exc:  # noqa: BLE001 - 清缓冲失败不影响取消语义
        logger.warning("取消任务时清插话缓冲失败（task_id=%s）：%s", ctx.task_id, exc)

    await _o()._run_proactive_hook(
        "on_task_finished",
        {
            "task_id": ctx.task_id,
            "run_id": ctx.run_id,
            "user_id": ctx.user_id,
            "agent_id": ctx.agent_id,
            "agent_name": ctx.agent_config.name,
            "session_id": ctx.session_id,
            "title": ctx.input_text.strip()[:80] or f"任务 {ctx.task_id}",
            "status": "cancelled",
            "result_summary": ctx.final_output or "任务已停止。",
            "completed_at": datetime.now(timezone.utc).isoformat(),
        },
    )


async def _resume_task_graph(ctx: _o().TaskRunContext, *, decision: Any = None) -> None:
    """plan 模式用户确认后，用 ``Command(resume=...)`` 续跑**同一 thread** 上挂起的图。

    P2/T21：取代 P1 的「手工依次调用 execute/persist/notify」（原 TODO(P2)）。
    **必须**复用共享图单例 + 原 ``thread_id``：否则 checkpointer 找不到挂起点，
    会从 START 重跑并再次命中 interrupt（spike 实测的静默失败模式）。

    P5/R5：进程重启后内存心跳已随旧进程消失，续跑前补启 ``(task_id, run_id)`` 心跳；
    否则本次续跑超过 90s 会被 Java 看门狗判 restarted。``run_id`` 为空（旧面包屑 /
    无 run 的历史任务）只 WARN 并跳过。停止路径（正常结束 / 异常 / 取消）统一由
    下方 ``finally`` 与 ``_handle_task_error`` / ``_mark_task_cancelled`` 清理。
    """
    from langgraph.types import Command  # noqa: WPS433

    graph = _o()._get_task_graph()
    # 必须与 ``_run_task_graph`` 用同一规则拼 thread_id，否则 checkpointer 找不到挂起点，
    # 会从 START 重跑（P4.5 §7.2）。R-07：旧 checkpoint 用面包屑恢复出的
    # ``legacy_thread_id`` 原样复用一次（合并前按 session 级 thread 挂起的任务）；
    # 新任务 ``legacy_thread_id`` 为空 → 仍按 ``task:{task_id}``。
    config = {
        "configurable": {
            "thread_id": _o()._task_thread_id(
                session_id=ctx.session_id,
                user_id=ctx.user_id,
                agent_id=ctx.agent_id,
                task_id=ctx.task_id,
                legacy_thread_id=ctx.legacy_thread_id or None,
            )
        }
    }

    clarify_wait = False
    plan_wait = False
    pause_wait = False
    try:
        # V3-P 安全点：恢复前重校验授权；已撤销则不 resume，直接走错误收尾（error 回调带 run_id）。
        _o()._assert_mandate_active(ctx.task_id)
        # R-12/B25-02 安全点：恢复后即将执行工具/副作用前，向 Java **实时**复核 mandate
        # （绕过 10s 缓存）。无 mandate 任务跳过；Java 不可用/revoked/伪造一律 fail-closed，
        # 抛出的异常由下方 ``except`` → ``_handle_task_error`` 收口，不 resume。
        await _o()._revalidate_resume_mandate(ctx)
        # P5/R5：与 R3 共用同一注册辅助；同进程内已有心跳时幂等跳过。
        # R-10P：续跑心跳同时续期 agent:status（长任务不被 90s TTL 判 idle）。
        _o()._start_run_heartbeat_for(
            ctx.task_id, ctx.run_id, user_id=ctx.user_id, agent_id=ctx.agent_id
        )
        from app.core import steer  # noqa: WPS433

        # SE-7B：进程重启/续跑后重建 run 级插话缓冲（幂等）。
        await steer.ensure_run(ctx.task_id, run_id=ctx.run_id, session_id=ctx.session_id)
        # WB-3d：checkpoint_resumed 只在中断恢复时记（AG-6 D8）。
        resume_kind, resume_hint = _o()._resume_kind_and_hint(decision)
        await _o()._emit_checkpoint_resumed(
            ctx=ctx,
            graph=graph,
            config=config,
            thread_id=str(config["configurable"]["thread_id"]),
            resume_kind=resume_kind,
            seq_hint=resume_hint,
        )
        # 2026-12-16（P1-3）：续跑同样受并发闸门与墙钟约束，避免确认后绕过首跑的护栏。
        resume_timeout_s = max(
            0, int(getattr(_o().settings, "agent_task_timeout_seconds", 0) or 0)
        )
        async with _o()._get_task_semaphore():
            resume_call = graph.ainvoke(Command(resume=decision), config=config)
            if resume_timeout_s > 0:
                result = await asyncio.wait_for(resume_call, timeout=resume_timeout_s)
            else:
                result = await resume_call
        if isinstance(result, dict):
            if "__interrupt__" in result and _is_pause_interrupt(
                    _first_interrupt_value(result)):
                interrupt_payload = _first_interrupt_value(result) or {}
                ctx.paused = True
                pause_wait = True
                await _o()._emit_checkpoint_saved(
                    ctx=ctx,
                    graph=graph,
                    config=config,
                    thread_id=str(config["configurable"]["thread_id"]),
                    node="pause_gate",
                    seq_hint=f"pause-{int((interrupt_payload or {}).get('step_order') or 0)}",
                )
                await _o()._remember_ctx_breadcrumb(ctx)
                await _o()._report_task_paused(ctx)
                logger.info("任务续跑后再次安全暂停：task_id=%s", ctx.task_id)
            elif "__interrupt__" in result and _is_clarify_interrupt(_first_interrupt_value(result)):
                interrupt_payload = _first_interrupt_value(result)
                await _o()._emit_checkpoint_saved(
                    ctx=ctx,
                    graph=graph,
                    config=config,
                    thread_id=str(config["configurable"]["thread_id"]),
                    node="clarify",
                    seq_hint=(
                        f"clarify-r{int((interrupt_payload or {}).get('round') or 0)}"
                        if isinstance(interrupt_payload, Mapping)
                        else "clarify"
                    ),
                )
                clarify_wait = True
                logger.info("澄清续跑后再次挂起（新一轮澄清）：task_id=%s", ctx.task_id)
            elif "__interrupt__" in result:
                await _o()._emit_checkpoint_saved(
                    ctx=ctx,
                    graph=graph,
                    config=config,
                    thread_id=str(config["configurable"]["thread_id"]),
                    node="await_confirmation",
                    seq_hint="plan",
                )
                # plan 模式下澄清解决后落到计划确认：与首跑同一处置（保留 ctx/心跳）。
                plan_wait = True
                await _o()._park_for_plan_confirmation(ctx, result)
            else:
                ctx.final_output = result.get("final_output") or ""
                ctx.error = result.get("error")
    except asyncio.CancelledError:
        ctx.cancelled = True
        logger.info("plan 续跑被取消：task_id=%s", ctx.task_id)
        await _mark_task_cancelled(ctx)
        raise
    except asyncio.TimeoutError:
        timeout_message = (
            f"任务续跑超时（上限 {resume_timeout_s} 秒），已中止；可调高预算/超时后重试"
        )
        ctx.error = timeout_message
        logger.error("plan 续跑超时：task_id=%s timeout=%ss", ctx.task_id, resume_timeout_s)
        await _o()._handle_task_error(ctx, TimeoutError(timeout_message))
    except Exception as exc:  # noqa: BLE001
        ctx.error = str(exc)
        logger.exception("plan 确认后续跑异常：task_id=%s", ctx.task_id)
        await _o()._handle_task_error(ctx, exc)
    finally:
        ctx.waiting_confirmation = plan_wait
        ctx.waiting_clarify = clarify_wait
        ctx.paused = pause_wait
        _o()._task_handles.pop(ctx.task_id, None)
        if clarify_wait or plan_wait or pause_wait:
            # 再次挂起（新一轮澄清 / 计划确认 / 暂停）：run 未结束，保留 ctx 与心跳。
            logger.info(
                "续跑后再次挂起（clarify=%s plan=%s pause=%s），保留运行上下文：task_id=%s",
                clarify_wait,
                plan_wait,
                pause_wait,
                ctx.task_id,
            )
        else:
            from app.core import steer  # noqa: WPS433

            # SE-7B：resume 走到终态同属 run 释放点（幂等）。
            await steer.end_run(ctx.task_id)
            # resume 已走到终态：此时才释放 ctx 与 run 心跳（挂起期间心跳一直在跑）。
            _o()._stop_run_heartbeat(ctx.task_id)
            _o()._running_tasks.pop(ctx.task_id, None)
            await _o()._release_task_claim(ctx.task_id)
            # V3-P：resume 结束即清撤销标记，避免泄漏到后续任务。
            _o()._revoked_mandates.pop(ctx.task_id, None)
            # V2-A1：审批挂起/已决记录随任务上下文释放清理（幂等）。
            _o()._purge_pending_permissions(ctx.task_id)
            # R-07：resume 已到终态 → 清面包屑（再次挂起的 clarify/plan 分支不清）。
            await _o()._clear_ctx_breadcrumb(ctx.task_id)
            # R-10P：resume 到终态同样删除 checkpoint（再次挂起分支不执行）。
            await _o()._delete_task_thread_checkpoints(ctx)
            _o()._task_parent_links.pop(ctx.task_id, None)
            _o()._cleanup_task_temp(ctx.task_id)


def _first_interrupt_value(result: Mapping[str, Any]) -> Any:
    """取 LangGraph ``__interrupt__`` 的首个挂起载荷（plan 确认 / clarify 卡）。

    兼容测试桩：``__interrupt__`` 可能是布尔/单个对象而非 list。
    """
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None
    if isinstance(interrupts, (list, tuple)):
        if not interrupts:
            return None
        first = interrupts[0]
    else:
        first = interrupts
    if isinstance(first, Mapping):
        return first.get("value")
    return getattr(first, "value", None)


def _is_clarify_interrupt(payload: Any) -> bool:
    """clarify 卡载荷带 resumeToken + status；plan 确认载荷带 plan_steps/ask。"""
    return isinstance(payload, Mapping) and "resumeToken" in payload and "status" in payload


def _is_pause_interrupt(payload: Any) -> bool:
    """AA-18：pause_gate 的挂起载荷（kind=run_pause）。"""
    return isinstance(payload, Mapping) and payload.get("kind") == "run_pause"


async def resume_task_graph_for_clarify(task_id: int, decision: Any) -> None:
    """SE-6B 方案 A：clarify 续跑复用 mandate 守卫 + run 心跳（经 ``_resume_task_graph``）。"""
    ctx = _o()._running_tasks.get(int(task_id))
    if ctx is None:
        ctx = await _o()._restore_ctx_breadcrumb(int(task_id))
    if ctx is None:
        logger.warning("clarify 续跑找不到运行上下文（任务可能已结束）：task_id=%s", task_id)
        return
    ctx.waiting_clarify = False
    # 澄清挂起时 Java 侧是 waiting_input；续跑必须推回 executing，
    # 否则前端仍走「回复」分支（/input），outbox/steer 无法接管运行中的发送。
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            task_id=ctx.task_id,
            status="executing",
            run_id=ctx.run_id,
        )
    except Exception as exc:  # noqa: BLE001 - 状态回调失败不阻断续跑
        logger.warning(
            "clarify 续跑前置 executing 状态回调失败：task_id=%s err=%s",
            ctx.task_id,
            type(exc).__name__,
        )
    await _o()._resume_task_graph(ctx, decision=decision)


def schedule_clarify_resume(context: Mapping[str, Any], decision: Mapping[str, Any]) -> None:
    """同步调度澄清续跑（HTTP 立即返回；后台任务完成 Command(resume)）。"""
    task_id = int(context.get("task_id") or 0)
    if not task_id:
        return
    asyncio.create_task(resume_task_graph_for_clarify(task_id, dict(decision)))


async def _stop_supervisor_task(ctx: _o().TaskRunContext) -> dict[str, Any]:
    """停止 supervisor 父任务：级联取消父/子句柄并停止全部相关 run 心跳（P5/R3）。

    子任务终态回调与父任务 ``cancelled`` 回调由 ``run_supervisor_task`` 的取消收尾
    路径统一发出（本函数只负责中断与句柄清理，避免重复回调）。
    """
    for child_id in list(ctx.child_task_ids):
        child_handle = _o()._task_handles.pop(child_id, None)
        if child_handle is not None and not child_handle.done():
            child_handle.cancel()
        _o()._stop_run_heartbeat(child_id)

    parent_handle = _o()._task_handles.pop(ctx.task_id, None)
    if parent_handle is not None and not parent_handle.done():
        parent_handle.cancel()
    _o()._stop_run_heartbeat(ctx.task_id)
    _o()._running_tasks.pop(ctx.task_id, None)
    await _o()._release_task_claim(ctx.task_id)
    logger.info(
        "已请求停止 supervisor 编排：parent_task_id=%s children=%s",
        ctx.task_id, sorted(ctx.child_task_ids),
    )
    return {"task_id": ctx.task_id, "status": "stopped"}


async def _forward_control_command(
    command: str, task_id: int, payload: Optional[dict[str, Any]] = None
) -> Optional[dict[str, Any]]:
    """多实例控制路由：把指令转发给持有该任务的实例并等待应答。

    本实例未持有任务时调用；无持有者应答 / Redis 不可用返回 ``None``（调用方按未找到处理）。
    远端执行抛出的 ApiError 在此还原抛出，保持单实例错误语义一致。
    """
    try:
        from app.core.ws_bus import get_ws_event_bus
    except Exception:  # noqa: BLE001
        return None
    reply = await get_ws_event_bus().request_control(command, task_id, payload or {})
    if reply is None:
        return None
    if not reply.get("ok"):
        err = reply.get("error") if isinstance(reply.get("error"), dict) else {}
        try:
            code = _o().ErrorCode(str(err.get("code")))
        except Exception:  # noqa: BLE001
            code = _o().ErrorCode.NOT_FOUND
        raise _o().ApiError(
            code,
            str(err.get("message") or "任务控制失败"),
            http_status=int(err.get("http_status") or 404),
        )
    result = reply.get("result")
    return result if isinstance(result, dict) else {}


async def handle_remote_control_command(
    command: str, task_id: int, payload: dict[str, Any]
) -> Optional[dict[str, Any]]:
    """跨实例控制指令处理器：仅当本实例持有该任务时执行并返回结果。"""
    if command == "resume":
        if task_id in _o()._running_tasks or task_id in _o()._resume_inflight:
            return await request_resume_task(task_id)
        ctx = await _o()._restore_ctx_breadcrumb(task_id)
        if ctx is None:
            return None
        _o()._running_tasks[task_id] = ctx
        return await request_resume_task(task_id)
    if task_id not in _o()._running_tasks:
        return None
    if command == "stop":
        return await _o().stop_task(task_id)
    if command == "pause":
        return await request_pause_task(task_id)
    if command == "mandate_revoked":
        return {
            "running": _o().notify_mandate_revoked(
                task_id, str(payload.get("reason") or "") or None
            )
        }
    if command == "permission":
        status = await _o().resolve_tool_permission_checked(
            task_id=task_id,
            request_id=str(payload.get("request_id") or ""),
            decision=str(payload.get("decision") or ""),
            tool=payload.get("tool"),
            args_hash=payload.get("args_hash"),
            policy_version=payload.get("policy_version"),
            run_id=payload.get("run_id"),
        )
        return {"status": status.value}
    return None


async def notify_mandate_revoked_routed(task_id: int, reason: Optional[str] = None) -> bool:
    """跨实例 Mandate 撤销通知：本地未持有时转发给持有实例（幂等 no-op 兜底）。"""
    if task_id in _o()._running_tasks:
        return _o().notify_mandate_revoked(task_id, reason)
    reply = await _forward_control_command(
        "mandate_revoked", task_id, {"reason": reason or ""}
    )
    if reply is None:
        logger.info("收到 Mandate 撤销通知，但任务未在运行（no-op）：task_id=%s", task_id)
        return False
    return bool(reply.get("running"))


async def request_pause_task(task_id: int) -> dict[str, Any]:
    """AA-18：请求在下一个安全边界暂停（不打断正在执行的工具批次）。"""
    ctx = _o()._running_tasks.get(task_id)
    if ctx is None:
        forwarded = await _forward_control_command("pause", task_id)
        if forwarded is not None:
            return forwarded
        raise _o().ApiError(_o().ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)
    if ctx.waiting_confirmation or ctx.waiting_clarify:
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID,
            "任务当前在等待用户输入，不能暂停",
            http_status=409,
        )
    if ctx.paused:
        return {"task_id": task_id, "status": "paused", "applied": True, "duplicate": True}
    if not ctx.cancelled:
        _o()._pause_requested.add(task_id)
    return {"task_id": task_id, "status": "pause_requested", "applied": True,
            "duplicate": False}


async def request_resume_task(task_id: int) -> dict[str, Any]:
    """AA-18：从 pause_gate checkpoint 续跑；同一 task 只允许一个续跑协程。"""
    if task_id in _o()._resume_inflight:
        return {"task_id": task_id, "status": "resuming", "applied": False,
                "duplicate": True}
    ctx = _o()._running_tasks.get(task_id)
    if ctx is None:
        ctx = await _o()._restore_ctx_breadcrumb(task_id)
        if ctx is not None:
            _o()._running_tasks[task_id] = ctx
    if ctx is None:
        forwarded = await _forward_control_command("resume", task_id)
        if forwarded is not None:
            return forwarded
        raise _o().ApiError(_o().ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)
    if not ctx.paused:
        if task_id in _o()._pause_requested:
            # 暂停请求尚未落到边界：撤销请求，用户继续执行。
            _o()._pause_requested.discard(task_id)
            return {"task_id": task_id, "status": "executing", "applied": False,
                    "reason": "pause_cancelled"}
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID,
            "任务当前不在暂停状态",
            http_status=409,
        )
    _o()._pause_requested.discard(task_id)
    ctx.paused = False
    ctx.waiting_confirmation = False
    ctx.waiting_clarify = False
    _o()._resume_inflight.add(task_id)
    handle = asyncio.create_task(
        _o()._resume_task_graph(ctx, decision={"kind": "run_resume"})
    )
    _o()._task_handles[task_id] = handle

    def _done(_task: asyncio.Task[Any]) -> None:
        _o()._resume_inflight.discard(task_id)
        if _o()._task_handles.get(task_id) is _task:
            _o()._task_handles.pop(task_id, None)

    handle.add_done_callback(_done)
    logger.info("任务恢复执行：task_id=%s run_id=%s", task_id, ctx.run_id)
    return {"task_id": task_id, "status": "executing", "applied": True,
            "duplicate": False}


async def stop_task(task_id: int) -> dict[str, Any]:
    """停止指定任务（``POST /api/v1/tasks/{task_id}/stop``，文档 12.2）。

    P2/T21：由「置 ``cancelled=True`` 等节点自查」升级为**真正中断图执行** ——
    对运行中的图协程调 ``Task.cancel()``，协程在下一次 ``await`` 处抛
    ``CancelledError`` 并释放上下文。

    【与卡片的偏差】T21 卡写「用 LangGraph 的 ``cancel`` 机制」，但实测
    **LangGraph 1.2.11 并无 ``cancel`` API**（``langgraph.types`` 只有
    ``interrupt`` / ``Command`` / 各类 Policy，无 cancel）。故落地为等价实现：
    **asyncio 层取消**，同样是「真正中断」，且不残留半执行状态。
    """
    ctx = _o()._running_tasks.get(task_id)
    if ctx is None:
        forwarded = await _forward_control_command("stop", task_id)
        if forwarded is not None:
            return forwarded
        raise _o().ApiError(_o().ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)

    _o()._pause_requested.discard(task_id)
    ctx.paused = False
    ctx.cancelled = True
    # P5/R3：supervisor 父任务走级联停止（父/子句柄 + 全部 run 心跳）。
    if ctx.is_supervisor:
        return await _stop_supervisor_task(ctx)
    # 触发 plan 等待中的 Event，避免任务卡在 waiting_input
    if not ctx.plan_confirmed_event.is_set():
        ctx.plan_confirmed_event.set()

    handle = _o()._task_handles.pop(task_id, None)
    if handle is not None and not handle.done():
        # 图正在跑（goal 模式 / plan 续跑中）→ 真正取消协程；
        # 状态置位由 _run_task_graph 的 CancelledError 分支负责，避免重复写。
        handle.cancel()
        logger.info("已请求取消任务图协程：task_id=%s", task_id)
    else:
        # 图已结束（含挂起在 interrupt、协程早已返回的 plan 模式）→ 直接置状态。
        await _mark_task_cancelled(ctx)

    _o()._stop_run_heartbeat(task_id)
    _o()._running_tasks.pop(task_id, None)
    await _o()._release_task_claim(task_id)
    logger.info("任务已停止：task_id=%s", task_id)
    return {"task_id": task_id, "status": "stopped"}


async def start_agent(
    agent_id: int, payload: Optional[_o().AgentStartRequest] = None
) -> dict[str, Any]:
    """启动 Agent（``POST /api/v1/agents/{agent_id}/start``，文档 12.3）。

    真实拉取 Agent 配置（含 API Key）由 Java 在请求体 ``AgentStartRequest`` 中带过来，本接口不主动拉。

    M1-H 阻塞 C 修复：据 ``agent_config.workspace_id`` 填充进程内 ``WorkspaceRegistry``，
    使通信中心第 0 步「工作区隔离」在运行期生效（不同工作区 Agent 之间拒绝通信）。
    """
    logger.info("启动 Agent：agent_id=%s", agent_id)
    workspace_id = payload.agent_config.workspace_id if payload is not None else None
    if workspace_id is not None:
        from app.core.comm.hub import get_workspace_registry

        get_workspace_registry().register(agent_id=agent_id, workspace_id=workspace_id)
        logger.info("已登记 Agent 工作区：agent_id=%s workspace_id=%s", agent_id, workspace_id)
    # PET-19：Agent 就绪是后端唯一的 idle 状态迁移，推送 metadata.pet_state=idle。
    # 老版本 Java 不带 payload 时拿不到 user_id，保持旧行为（不发事件）。
    if payload is not None:
        try:
            await _o()._emit_agent_status_with_pet(
                user_id=payload.user_id,
                agent_id=agent_id,
                agent_name=payload.agent_config.name,
                status="idle",
                task_id=None,
                message="Agent 已就绪，等待任务下发",
                pet_state="idle",
            )
        except Exception:  # noqa: BLE001 - 状态推送失败不阻断 Agent 启动
            logger.warning("Agent 就绪状态推送失败（不影响启动）：agent_id=%s", agent_id, exc_info=True)
    return {"agent_id": agent_id, "status": "idle", "message": "Agent 已就绪，等待任务下发"}


async def stop_agent(agent_id: int) -> dict[str, Any]:
    """停止 Agent（``POST /api/v1/agents/{agent_id}/stop``，文档 12.4）。

    P2/T21：对该 Agent 的所有运行中任务**真正中断图执行**（取消图协程，见 ``stop_task``
    中关于「LangGraph 无 ``cancel`` API」的偏差说明），再清 Redis 状态。
    """
    logger.info("停止 Agent：agent_id=%s", agent_id)
    from app.core.state import clear_agent_status

    # 移除工作区登记（M1-H 阻塞 C：停止后不再参与隔离判定）
    from app.core.comm.hub import get_workspace_registry

    get_workspace_registry().unregister(agent_id=agent_id)

    # 收集该 Agent 的所有运行中任务
    related = [ctx for ctx in _o()._running_tasks.values() if ctx.agent_id == agent_id]
    for ctx in related:
        ctx.cancelled = True
        if not ctx.plan_confirmed_event.is_set():
            ctx.plan_confirmed_event.set()
        handle = _o()._task_handles.pop(ctx.task_id, None)
        if handle is not None and not handle.done():
            # 运行中 → 真正取消协程；状态置位由 CancelledError 分支负责
            handle.cancel()
        else:
            await _mark_task_cancelled(ctx)
        _o()._stop_run_heartbeat(ctx.task_id)
        _o()._running_tasks.pop(ctx.task_id, None)
        await _o()._release_task_claim(ctx.task_id)

    # 清 Redis 状态（按 user_id 维度逐个清；P1 简化：遍历相关任务上下文）
    for ctx in related:
        try:
            await clear_agent_status(ctx.user_id, agent_id)
        except Exception:  # noqa: BLE001
            logger.debug("清 Redis 状态失败：agent_id=%s user_id=%s", agent_id, ctx.user_id)

    return {"agent_id": agent_id, "status": "stopped", "stopped_tasks": len(related)}


_PLAN_APPROVE_TEXTS = frozenset(
    {
        "确认",
        "确认执行",
        "确认执行计划",
        "确认并执行",
        "同意",
        "同意执行",
        "同意执行计划",
        "批准",
        "执行",
        "执行计划",
        "开始",
        "开始执行",
        "可以",
        "好",
        "好的",
        "行",
        "没问题",
        "继续",
        "确定",
        "yes",
        "y",
        "ok",
        "okay",
        "approve",
        "approved",
        "confirm",
        "confirmed",
        "go",
        "run",
        "sure",
    }
)


_PLAN_TEXT_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:~～\"'“”‘’（）()\[\]{}]+")


def _is_explicit_approval_text(text: str) -> bool:
    """只有**显式确认词**才算 approve（R-02：自由文本不再默认确认）。"""
    normalized = _PLAN_TEXT_PUNCT_RE.sub("", (text or "").strip().lower())
    return bool(normalized) and normalized in _PLAN_APPROVE_TEXTS


async def _notify_plan_revise_limit(ctx: _o().TaskRunContext) -> None:
    """revise 超限时保持 waiting 并提示（不改任务状态、不推进图）。"""
    try:
        await _o()._emit_persistent_notify(
            {"task_id": ctx.task_id, "user_id": ctx.user_id},
            key_suffix="plan_revise_limit",
            event=_o().build_notification(
                notification_type="waiting_input",
                agent_id=ctx.agent_id,
                agent_name=ctx.agent_config.name,
                title="计划修改已达上限",
                content=(
                    f"计划最多重规划 {_o().PLAN_MAX_REVISIONS} 次；"
                    "请确认或拒绝当前计划，或拒绝后重新发起任务。"
                ),
                priority="high",
            ),
            quiet=False,
        )
    except Exception:  # noqa: BLE001 - 提示失败不改变「保持等待」事实
        logger.warning("revise 超限提示发送失败：task_id=%s", ctx.task_id)


INPUT_RESUME_TTL_SECONDS = 600


INPUT_RESUME_BACKEND_ENV = "VERBOT_INPUT_RESUME_BACKEND"


_INPUT_RESUME_KEY_TEMPLATE = "orchestrator:input-resume:{task_id}:{input_type}:{content_hash}"


_INPUT_RESUME_MEMORY: dict[str, tuple[float, str]] = {}


def _input_resume_redis() -> Any:
    """取 ``/input`` 幂等用的 Redis 客户端；memory 后端或读取失败返回 None。"""
    backend = (os.getenv(INPUT_RESUME_BACKEND_ENV, "redis") or "redis").strip().lower()
    if backend in ("memory", "off", "disabled", "0"):
        return None
    try:
        from app.core.state import get_redis

        return get_redis()
    except Exception:  # noqa: BLE001 - 初始化失败退化为进程内兜底
        return None


def _input_content_hash(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def _input_resume_key(task_id: int, content: str, input_type: _o().InputType) -> str:
    return _INPUT_RESUME_KEY_TEMPLATE.format(
        task_id=int(task_id),
        input_type=str(input_type),
        content_hash=_input_content_hash(content),
    )


def _peek_input_resume_memory(key: str) -> Optional[str]:
    item = _INPUT_RESUME_MEMORY.get(key)
    if not item:
        return None
    expires_at, value = item
    if _o().time.monotonic() > expires_at:
        _INPUT_RESUME_MEMORY.pop(key, None)
        return None
    return value


def _remember_input_resume_memory(key: str, value: str) -> None:
    _INPUT_RESUME_MEMORY[key] = (_o().time.monotonic() + INPUT_RESUME_TTL_SECONDS, value)


async def _claim_input_resume(key: str, placeholder: str) -> Optional[str]:
    """SETNX 抢占 /input 幂等键；返回首次结果（重复请求不再 resume），抢到返回 None。"""
    redis = _input_resume_redis()
    if redis is not None:
        try:
            existing = _decode_redis_value(await redis.get(key))
            if existing:
                return existing
            claimed = await redis.set(key, placeholder, nx=True, ex=INPUT_RESUME_TTL_SECONDS)
            if claimed:
                return None
            return _decode_redis_value(await redis.get(key)) or placeholder
        except Exception:  # noqa: BLE001 - Redis 不可用退化为进程内去重
            logger.warning("/input 幂等键不可用（Redis 异常），退化为进程内去重")
    existing = _peek_input_resume_memory(key)
    if existing:
        return existing
    _remember_input_resume_memory(key, placeholder)
    return None


async def _store_input_resume_result(key: str, result: Mapping[str, Any]) -> None:
    raw = json.dumps(dict(result), ensure_ascii=False)
    redis = _input_resume_redis()
    if redis is not None:
        try:
            await redis.set(key, raw, ex=INPUT_RESUME_TTL_SECONDS)
            return
        except Exception:  # noqa: BLE001 - 结果缓存失败只影响重复请求的响应体
            pass
    _remember_input_resume_memory(key, raw)


async def _release_input_resume(key: str) -> None:
    """校验失败/调度异常时释放占位，允许用户重试同一输入。"""
    redis = _input_resume_redis()
    if redis is not None:
        try:
            await redis.delete(key)
        except Exception:  # noqa: BLE001
            pass
    _INPUT_RESUME_MEMORY.pop(key, None)


async def submit_user_input(
    *,
    task_id: int,
    content: str,
    input_type: _o().InputType,
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    """``/input`` 续跑入口（R-10P 幂等包装）。

    同一 ``task_id + content_hash + input_type`` 10 分钟内只 resume 一次
    （Redis SETNX，内存兜底）；重复请求直接返回首次结果，不再推进图。
    """
    key = _input_resume_key(task_id, content, input_type)
    placeholder = json.dumps(
        {"task_id": task_id, "status": "processing", "next": "resume"},
        ensure_ascii=False,
    )
    existing = await _claim_input_resume(key, placeholder)
    if existing is not None:
        try:
            data = json.loads(existing)
        except (TypeError, ValueError):
            data = {"task_id": task_id, "status": "processing", "next": "resume"}
        logger.info("/input 幂等命中（不重复 resume）：task_id=%s", task_id)
        return data

    try:
        result = await _submit_user_input_unlocked(
            task_id=task_id,
            content=content,
            input_type=input_type,
            session_id=session_id,
        )
    except BaseException:
        # 参数/状态校验失败或调度异常：释放占位，允许用户重试同一输入。
        await _release_input_resume(key)
        raise
    if isinstance(result, Mapping):
        await _store_input_resume_result(key, result)
    return dict(result) if isinstance(result, Mapping) else result


async def _submit_user_input_unlocked(
    *,
    task_id: int,
    content: str,
    input_type: _o().InputType,
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    """把用户回复转给 waiting_input 状态的任务（``POST /api/v1/tasks/{task_id}/input``，文档 12.5）。

    P1 用例：plan 模式下用户确认计划后，Java 转发确认消息到本接口。
    P2/T21：改为用 ``Command(resume=...)`` 续跑挂起在 ``await_confirmation`` 上的图。
    P4.5：``session_id`` 由契约新增（必填）。**续跑必须复用挂起时的会话**——
    图挂起时 ``thread_id`` 已按当时的 ``session_id`` 定下，这里若改用别的会话，
    checkpointer 找不到挂起点会从 START 静默重跑，故以上下文里的值为准。
    R-02：**删除 ``confirmed=True`` 硬编码**——只有显式确认词才 approve；
    其它自由文本按「修改意见」转 revise（最多 1 次），超限保持 waiting 并提示。
    """
    ctx = _o()._running_tasks.get(task_id)
    if ctx is None:
        # 进程重启过：内存 ctx 没了，但 checkpoint 已落盘、面包屑还在 Redis，
        # 按面包屑重建 ctx 后照常续跑（thread_id 由 session_id 或 legacy 规则拼出）。
        ctx = await _o()._restore_ctx_breadcrumb(task_id)
        if ctx is not None:
            ctx.waiting_confirmation = True
            _o()._running_tasks[task_id] = ctx
            logger.info("从面包屑恢复任务上下文（进程重启后续跑）：task_id=%s", task_id)
    if ctx is None:
        raise _o().ApiError(_o().ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)

    # P4.5 §7.2：以挂起时的会话为准，不因入参改变 thread_id（否则续不上）。
    if session_id and session_id != ctx.session_id:
        logger.warning(
            "续写请求的 session_id 与挂起时会话不一致（以挂起时为准）：task_id=%s req=%s ctx=%s",
            task_id, session_id, ctx.session_id or "<legacy>",
        )

    # SE-6B §5.4 建议守卫：澄清挂起期间用户直接从会话输入框发消息 →
    # 当作「其他补充」续跑澄清卡（而不是报 40001）。plan 确认挂起不在此列。
    from app.core import clarify as clarify_core  # noqa: WPS433
    from app.core import ask_user as ask_user_core  # noqa: WPS433

    if await ask_user_core.has_pending(task_id):
        logger.info("ask_user 挂起期间的会话输入按「其他补充」作答：task_id=%s", task_id)
        try:
            return await ask_user_core.resume_from_other(task_id, content)
        except ask_user_core.AskUserError as exc:
            raise _o().ApiError(_o().ErrorCode.PARAM_INVALID, str(exc), http_status=409) from exc

    clarify_ctx = await clarify_core.read_clarify_context(task_id)
    if (
        clarify_ctx
        and str(clarify_ctx.get("status") or "") == clarify_core.STATUS_AWAITING_INPUT
        and not ctx.waiting_confirmation
    ):
        card = clarify_ctx.get("card") or {}
        logger.info("澄清挂起期间的会话输入按「其他补充」续跑：task_id=%s", task_id)
        return await clarify_core.resume_clarify(
            task_id=task_id,
            resume_token=str(card.get("resumeToken") or ""),
            session_id=ctx.session_id or session_id,
            other_text=content,
            deps=clarify_core.ClarifyDeps(schedule_resume=schedule_clarify_resume),
        )

    if not ctx.waiting_confirmation:
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID,
            f"任务 {task_id} 当前不在等待用户确认状态",
            http_status=400,
        )

    # V3-P：等待用户确认期间被撤销 → 不 resume，直接走错误收尾（error 回调带 run_id）。
    try:
        _o()._assert_mandate_active(task_id)
    except _o().MandateRevokedError as exc:
        _o()._task_handles.pop(task_id, None)
        ctx.waiting_confirmation = False
        await _o()._handle_task_error(ctx, exc)
        return {"task_id": task_id, "status": "error", "message": str(exc)}

    logger.info("用户输入回复：task_id=%s input_type=%s content=%r", task_id, input_type, content[:50])

    # R-02：显式确认词才 approve；其它自由文本转 revise（最多 1 次），不默认确认。
    if _is_explicit_approval_text(content):
        decision: dict[str, Any] = {
            "confirmed": True,
            "content": content,
            "input_type": str(input_type),
        }
        status, next_action = "confirmed", "execute"
    elif int(ctx.plan_revision or 0) >= _o().PLAN_MAX_REVISIONS:
        # 超限：不 resume，保持 waiting_input 并提示（陷阱 7：避免无限重规划）。
        await _notify_plan_revise_limit(ctx)
        logger.info("自由文本转 revise 超限，保持等待：task_id=%s", task_id)
        return {
            "task_id": task_id,
            "status": "waiting_input",
            "message": (
                f"计划最多重规划 {_o().PLAN_MAX_REVISIONS} 次，请确认或拒绝当前计划。"
            ),
        }
    else:
        decision = {
            "decision": "revise",
            "confirmed": False,
            "content": content,
            "input_type": str(input_type),
            "instruction": content.strip()[:500],
        }
        # 乐观预占一次重规划额度：防止重规划还没跑完时又收到一条自由文本。
        ctx.plan_revision = int(ctx.plan_revision or 0) + 1
        status, next_action = "revised", "plan"

    # P5/V4：resume **不落** effect 队列（无幂等判定，重放会重复续跑；
    # 推迟到 V7 或后续新增 Java 状态查询后实现）。正常续跑仍走下方直连逻辑。
    ctx.waiting_confirmation = False
    handle = asyncio.create_task(_o()._resume_task_graph(ctx, decision=decision))
    _o()._task_handles[task_id] = handle

    if status == "confirmed":
        return {"task_id": task_id, "status": "confirmed", "next": "execute"}
    return {"task_id": task_id, "status": status, "next": next_action}


PLAN_DECISION_TTL_SECONDS = 600


_PLAN_DECISION_MEMORY: dict[str, tuple[float, str]] = {}


def _plan_decision_key(
    task_id: int, expected_plan_hash: Optional[str], decision: str
) -> str:
    return (
        f"orchestrator:plan-decision:{int(task_id)}:"
        f"{(expected_plan_hash or '-').strip() or '-'}:{decision}"
    )


def _decode_redis_value(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    return str(raw)


def _remember_plan_decision_memory(key: str, value: str) -> None:
    _PLAN_DECISION_MEMORY[key] = (_o().time.monotonic() + PLAN_DECISION_TTL_SECONDS, value)


def _peek_plan_decision_memory(key: str) -> Optional[str]:
    item = _PLAN_DECISION_MEMORY.get(key)
    if not item:
        return None
    expires_at, value = item
    if _o().time.monotonic() > expires_at:
        _PLAN_DECISION_MEMORY.pop(key, None)
        return None
    return value


async def _claim_plan_decision(key: str, placeholder: str) -> Optional[str]:
    """SETNX 抢占幂等键；返回已存在的首次结果（本请求不应推进图），抢到返回 None。"""
    try:
        from app.core.state import get_redis

        redis = get_redis()
        existing = _decode_redis_value(await redis.get(key))
        if existing:
            return existing
        claimed = await redis.set(key, placeholder, nx=True, ex=PLAN_DECISION_TTL_SECONDS)
        if claimed:
            return None
        return _decode_redis_value(await redis.get(key)) or placeholder
    except Exception:  # noqa: BLE001 - Redis 不可用时退化为进程内幂等
        logger.warning("计划决策幂等键不可用（Redis 异常），退化为进程内去重")
        existing = _peek_plan_decision_memory(key)
        if existing:
            return existing
        _remember_plan_decision_memory(key, placeholder)
        return None


async def _store_plan_decision_result(key: str, result: Mapping[str, Any]) -> None:
    raw = json.dumps(dict(result), ensure_ascii=False)
    try:
        from app.core.state import get_redis

        await get_redis().set(key, raw, ex=PLAN_DECISION_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - 结果缓存失败只影响重复请求的响应体
        _remember_plan_decision_memory(key, raw)


async def _release_plan_decision(key: str) -> None:
    """校验失败时释放占位，避免重试被误判为重复请求。"""
    try:
        from app.core.state import get_redis

        await get_redis().delete(key)
    except Exception:  # noqa: BLE001
        pass
    _PLAN_DECISION_MEMORY.pop(key, None)


async def submit_plan_decision(
    *,
    task_id: int,
    decision: str,
    plan_steps: Optional[list[dict[str, Any]]] = None,
    instruction: Optional[str] = None,
    expected_plan_hash: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    """处理 ``POST /api/v1/tasks/{task_id}/plan-decision``（R-02）。

    幂等：``task_id + expected_plan_hash + decision`` 10 分钟内只生效一次
    （Redis SETNX；重复请求返回首次结果，不重复推进图）。

    - approve/edit：``Command(resume=...)`` 恢复挂起图，条件边进入 execute；
    - reject：恢复后进入 ``plan_rejected``（通知 + final_output，不执行、不调用 stop）；
    - revise：带 instruction 回 ``plan`` 重规划（最多 1 次，超限保持 waiting）。
    """
    decision = (decision or "").strip().lower()
    if decision not in _o().PLAN_DECISION_VALUES:
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID,
            f"不支持的计划决策：{decision or '<empty>'}",
            http_status=400,
        )
    if decision == "edit" and not plan_steps:
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID, "edit 决策必须携带 plan_steps", http_status=400
        )

    key = _plan_decision_key(task_id, expected_plan_hash, decision)
    placeholder = json.dumps(
        {"task_id": task_id, "decision": decision, "status": "processing"},
        ensure_ascii=False,
    )
    existing = await _o()._claim_plan_decision(key, placeholder)
    if existing is not None:
        try:
            data = json.loads(existing)
        except (ValueError, TypeError):
            data = {"task_id": task_id, "decision": decision, "status": "processing"}
        logger.info(
            "计划决策幂等命中（不重复推进图）：task_id=%s decision=%s", task_id, decision
        )
        return data

    try:
        ctx = _o()._running_tasks.get(task_id)
        if ctx is None:
            ctx = await _o()._restore_ctx_breadcrumb(task_id)
            if ctx is not None:
                ctx.waiting_confirmation = True
                _o()._running_tasks[task_id] = ctx
                logger.info("从面包屑恢复任务上下文（计划决策）：task_id=%s", task_id)
        if ctx is None:
            raise _o().ApiError(
                _o().ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404
            )
        if not ctx.waiting_confirmation:
            raise _o().ApiError(
                _o().ErrorCode.PARAM_INVALID,
                f"任务 {task_id} 当前不在等待计划确认状态",
                http_status=400,
            )
        if session_id and ctx.session_id and session_id != ctx.session_id:
            logger.warning(
                "计划决策的 session_id 与挂起时会话不一致（以挂起时为准）：task_id=%s req=%s ctx=%s",
                task_id,
                session_id,
                ctx.session_id,
            )

        # V3-P：与 /input 同口径，恢复前重校验授权（已撤销 → 错误收尾，不 resume）。
        try:
            _o()._assert_mandate_active(task_id)
        except _o().MandateRevokedError as exc:
            _o()._task_handles.pop(task_id, None)
            ctx.waiting_confirmation = False
            await _o()._handle_task_error(ctx, exc)
            result = {
                "task_id": task_id,
                "decision": decision,
                "plan_hash": ctx.plan_hash,
                "plan_version": int(ctx.plan_version or 0),
                "status": "error",
                "message": str(exc),
            }
            await _o()._store_plan_decision_result(key, result)
            return result

        current_steps = list(ctx.confirmed_plan_steps or [])
        current_hash = ctx.plan_hash or _o()._safe_plan_hash(current_steps)
        current_version = int(ctx.plan_version or 0)
        current_revision = int(ctx.plan_revision or 0)

        if decision == "revise" and current_revision >= _o().PLAN_MAX_REVISIONS:
            await _notify_plan_revise_limit(ctx)
            result = {
                "task_id": task_id,
                "decision": decision,
                "plan_hash": current_hash,
                "plan_version": current_version,
                "status": "waiting_input",
                "message": (
                    f"计划最多重规划 {_o().PLAN_MAX_REVISIONS} 次，请确认或拒绝当前计划。"
                ),
            }
            await _o()._store_plan_decision_result(key, result)
            return result

        # 计算响应里的 hash/version（与图内同源推导；图节点会再做一次权威计算）。
        response_hash: Optional[str] = current_hash
        response_version = current_version
        if decision in ("edit", "approve") and plan_steps:
            try:
                candidate = _o().canonicalize_plan_steps(plan_steps)
            except (ValueError, TypeError) as exc:
                raise _o().ApiError(
                    _o().ErrorCode.PARAM_INVALID, f"计划步骤不合法：{exc}", http_status=400
                )
            if decision == "edit" or _o()._plan_signature(candidate) != _o()._plan_signature(current_steps):
                response_hash = _o().compute_plan_hash(candidate)
                response_version = current_version + 1 if current_version > 0 else 1
        elif decision == "revise":
            # 重规划后的新计划由 plan 节点生成；此处不伪造 hash。
            response_hash = None
            response_version = current_version + 1 if current_version > 0 else 1

        resume: dict[str, Any] = {
            "decision": decision,
            "content": "",
            "input_type": "text",
        }
        if plan_steps:
            resume["plan_steps"] = plan_steps
        if instruction:
            resume["instruction"] = instruction[:500]
        if expected_plan_hash:
            resume["expected_plan_hash"] = expected_plan_hash

        ctx.waiting_confirmation = False
        if decision == "revise":
            # 乐观预占重规划额度（与 /input 同口径）。
            ctx.plan_revision = current_revision + 1
        handle = asyncio.create_task(_o()._resume_task_graph(ctx, decision=resume))
        _o()._task_handles[task_id] = handle

        status = "cancelled" if decision == "reject" else (
            "waiting_input" if decision == "revise" else "executing"
        )
        result = {
            "task_id": task_id,
            "decision": decision,
            "plan_hash": response_hash,
            "plan_version": response_version,
            "status": status,
            "message": f"已受理计划决策：{decision}",
        }
        await _o()._store_plan_decision_result(key, result)
        return result
    except Exception:
        # 校验失败/调度异常：释放幂等占位，允许用户重试同一决策。
        await _o()._release_plan_decision(key)
        raise


_CTX_BREADCRUMB_KEY = "orchestrator:ctx:{task_id}"


_CTX_BREADCRUMB_TTL = 7 * 24 * 3600


async def _remember_ctx_breadcrumb(ctx: _o().TaskRunContext) -> None:
    """任务启动时留一份最小上下文（失败不影响主流程）。

    ``get_redis()`` 是 asyncio 客户端：这里必须 await，否则协程不执行、静默丢数据
    （第一版就是这么写的，重启后 key 为空、照样 404）。
    """
    try:
        from app.core.state import get_redis

        payload = json.dumps(
            {
                "user_id": ctx.user_id,
                "agent_id": ctx.agent_id,
                "session_id": ctx.session_id,
                # R-07：记录本次挂起所用的真实 thread。新任务写 ``task:{task_id}``；
                # 旧 checkpoint 恢复出的 ctx 透传原旧 thread（不在恢复时改写成新规则）。
                "thread_id": ctx.legacy_thread_id
                or _o()._task_thread_id(
                    session_id=ctx.session_id,
                    user_id=ctx.user_id,
                    agent_id=ctx.agent_id,
                    task_id=ctx.task_id,
                ),
                # P5/R5：重启后续跑要按原 run 补心跳/回调，run_id 必须随面包屑存活。
                "run_id": ctx.run_id,
                "workspace_path": ctx.workspace_path,
                "workspace_paths": list(ctx.workspace_paths or [ctx.workspace_path]),
                "input_text": ctx.input_text,
                "command_mode": ctx.command_mode,
                "token_budget": ctx.token_budget,
                # R-10P：delegate/团队子任务的父任务 id（重启后续跑仍可识别层级）。
                "parent_task_id": ctx.parent_task_id,
                # V2-A1：策略版本随面包屑存活；缺失（旧面包屑）时续跑审批 fail-closed。
                "mandate_policy_version": ctx.mandate_policy_version,
                # B25-02：mandate 快照随面包屑存活，重启后 resume 仍能向 Java 实时复核；
                # 旧面包屑无这两个字段 → 恢复为 0/[]（无 mandate 任务，保持旧行为）。
                "mandate_id": ctx.mandate_id,
                "mandate_allowed_tools": list(ctx.mandate_allowed_tools or []),
                # R-02：计划快照 hash/version/重规划次数（缺失 = 旧面包屑，按无 hash 兼容）。
                "plan_hash": ctx.plan_hash,
                "plan_version": ctx.plan_version,
                "plan_revision": ctx.plan_revision,
                # AA-18：暂停态随面包屑存活；进程重启后 resume 仍能识别。
                "paused": bool(ctx.paused),
            },
            ensure_ascii=False,
        )
        await get_redis().setex(
            _CTX_BREADCRUMB_KEY.format(task_id=ctx.task_id), _CTX_BREADCRUMB_TTL, payload
        )
    except Exception:  # noqa: BLE001 - 面包屑只是重启后的救援信息
        logger.debug("写任务上下文面包屑失败：task_id=%s", ctx.task_id, exc_info=True)


async def _clear_ctx_breadcrumb(task_id: int) -> None:
    """终态（done/error/cancelled）删除面包屑。

    不删的后果：任务已结束但重启后仍能按面包屑恢复 ctx 并尝试 resume，
    前端也会看到一个永远续不上的"可回复"任务。清理是 best-effort（Redis 不可用只记日志）。
    """
    try:
        from app.core.state import get_redis

        await get_redis().delete(_CTX_BREADCRUMB_KEY.format(task_id=task_id))
    except Exception:  # noqa: BLE001 - 清理失败不改变任务终态
        logger.debug("删除任务上下文面包屑失败：task_id=%s", task_id, exc_info=True)


def _restore_workspace_paths(primary: str, raw_paths: Any) -> list[str]:
    """LA-13：从面包屑恢复多文件夹白名单（旧面包屑缺字段时回退 [primary]）。"""
    paths: list[str] = []
    if primary:
        paths.append(primary)
    if isinstance(raw_paths, (list, tuple)):
        for item in raw_paths:
            if isinstance(item, str) and item.strip() and item not in paths:
                paths.append(item)
    return paths


async def _restore_ctx_breadcrumb(task_id: int) -> Optional[_o().TaskRunContext]:
    """按面包屑重建运行上下文；没有面包屑返回 None（调用方照旧报 404）。"""
    try:
        from app.core.state import get_redis

        raw = await get_redis().get(_CTX_BREADCRUMB_KEY.format(task_id=task_id))
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        data = json.loads(raw)
        agent_id = int(data["agent_id"])
        session_id = data.get("session_id") or ""
        # R-07：优先用面包屑记录的真实 thread（新面包屑写 ``task:{task_id}``，旧 checkpoint
        # 恢复出的 ctx 也写原旧 thread）。字段缺失 = 合并前写入的旧面包屑：
        # 按【旧 session 级规则】回退一次，否则续跑会拼出新 thread 而找不到挂起点。
        legacy_thread_id = str(data.get("thread_id") or "") or _o()._legacy_task_thread_id(
            session_id=session_id,
            user_id=int(data["user_id"]),
            agent_id=agent_id,
            task_id=task_id,
        )
        # B25-02：旧面包屑无 mandate 快照 → 0/[]（无 mandate 任务，保持旧行为）；
        # 新面包屑带回 mandate_id/工具集后，重启续跑才能先向 Java 实时复核。
        raw_tools = data.get("mandate_allowed_tools")
        mandate_allowed_tools = (
            [item for item in raw_tools if isinstance(item, str)]
            if isinstance(raw_tools, (list, tuple))
            else []
        )
        return _o().TaskRunContext(
            task_id=task_id,
            agent_id=agent_id,
            user_id=int(data["user_id"]),
            command_mode=data.get("command_mode") or "plan",
            workspace_path=data.get("workspace_path") or "",
            workspace_paths=_restore_workspace_paths(
                data.get("workspace_path") or "", data.get("workspace_paths")
            ),
            input_text=data.get("input_text") or "",
            # 图状态由 checkpoint 提供，这里的 agent_config 只用于状态回调/报错，
            # 不需要也不应该重新查库（重启后 agent 可能已被改过）。
            agent_config=_o().AgentConfig(id=agent_id, name="restored", system_prompt=""),
            # P4.5：必须带回 session_id（短期记忆分桶/事件仍按会话）；
            # R-07 起主图 thread_id 不再由它决定，改由上面的 legacy_thread_id 回退。
            session_id=session_id,
            # R-07：旧 thread 只复用这一次；续跑到终态后由新任务按任务级规则重新挂起。
            legacy_thread_id=legacy_thread_id,
            # P5/R5：旧面包屑无 run_id → 空串；续跑心跳 WARN 跳过，回调也不带 run。
            run_id=data.get("run_id") or "",
            token_budget=data.get("token_budget"),
            # V2-A1：旧面包屑无该字段 → 空串；续跑审批按 approval_unavailable 拒绝。
            mandate_policy_version=str(data.get("mandate_policy_version") or ""),
            # B25-02：旧面包屑无 mandate 快照 → 0/[]（无 mandate 任务，保持旧行为）。
            mandate_id=int(data.get("mandate_id") or 0),
            mandate_allowed_tools=mandate_allowed_tools,
            # R-02：旧面包屑无计划快照 → hash=None/version=0/revision=0（按旧任务兼容）。
            plan_hash=data.get("plan_hash") or None,
            plan_version=int(data.get("plan_version") or 0),
            plan_revision=int(data.get("plan_revision") or 0),
            # R-10P：旧面包屑无父任务字段 → None（顶层任务，行为不变）。
            parent_task_id=(
                int(data["parent_task_id"])
                if data.get("parent_task_id") is not None
                else None
            ),
            # AA-18：旧面包屑无该字段 → False（未暂停，保持旧行为）。
            paused=bool(data.get("paused")),
        )
    except Exception:  # noqa: BLE001
        logger.warning("读任务上下文面包屑失败：task_id=%s", task_id, exc_info=True)
        return None
