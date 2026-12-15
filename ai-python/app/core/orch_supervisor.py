"""多 Agent 监督/委派：TaskScheduler、ManagerAgent、supervisor 与 delegate 子 run。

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


def _o() -> Any:
    from app.core import orchestrator as _orch

    return _orch


TaskState = Literal[
    "pending", "ready", "running", "waiting_input", "done", "error", "cancelled", "timeout"
]


TERMINAL_TASK_STATES: frozenset[str] = frozenset({"done", "error", "cancelled", "timeout"})


FAILED_TASK_STATES: frozenset[str] = frozenset({"error", "timeout", "cancelled"})


_CONTRACT_TASK_STATUS: dict[str, str] = {
    "pending": "planning",
    "ready": "planning",
    "running": "executing",
    "waiting_input": "waiting_input",
    "done": "done",
    "error": "error",
    "timeout": "error",
    "cancelled": "cancelled",
}


@dataclass
class Subtask:
    """一个子任务（Auto 模式下由父任务拆解而来）。

    落库对齐：``task_id`` 为子任务在 ``tasks`` 表中的主键；``parent_task_id`` 指向父任务
    （``schema.sql`` 已有该列，``fk_tasks_parent_task_id ON DELETE SET NULL``）——
    **不新建表**（M1-E / T21）。
    """

    task_id: int
    agent_id: int
    description: str
    parent_task_id: Optional[int] = None
    #: 子任务在 Java ``task_runs`` 的 run_id（P5/D4）：回调状态 + 心跳原样带回；
    #: 空表示旧请求（Java 未建子任务 run），维持旧行为。
    run_id: Optional[str] = None
    depends_on: tuple[int, ...] = ()
    workspace_id: Optional[int] = None
    command_mode: _o().CommandMode = "goal"
    status: TaskState = "pending"
    result: Optional[str] = None
    error: Optional[str] = None
    attempts: int = 0
    started_at: Optional[float] = None
    finished_at: Optional[float] = None

    def is_terminal(self) -> bool:
        return self.status in TERMINAL_TASK_STATES

    def to_descriptor(self) -> dict[str, Any]:
        """子任务描述符（含 ``parent_task_id``）：供 Java 据此在 ``tasks`` 建子任务行。

        Python 不写业务表（ADR §5），故以描述符形式向 Java 暴露父子关系；
        状态更新仍走既有 ``PUT /api/v1/callback/tasks/{task_id}/status`` 回调。
        """
        return {
            "task_id": self.task_id,
            "run_id": self.run_id,
            "parent_task_id": self.parent_task_id,
            "agent_id": self.agent_id,
            "workspace_id": self.workspace_id,
            "description": self.description,
            "depends_on": list(self.depends_on),
            "status": self.status,
        }


@dataclass(frozen=True)
class SchedulerLimits:
    """调度器预算上限（纯规则）。"""

    #: 单父任务子任务数上限（P2落地设计 §3.1.2 约束 2：≤4）
    max_children_per_parent: int = 4
    #: 最大并行 worker 数（≤4，ADR §9）
    max_concurrent: int = 4
    #: 单子任务超时（秒）：超时即转 ``timeout``（预算硬兜底，先于任何语义判断）
    task_timeout_seconds: float = 600.0
    #: 同一 Agent 同时运行的任务数上限（约束 2：≤1，避免 ``_running_tasks`` 冲突）
    max_concurrent_per_agent: int = 1


class TaskScheduler:
    """轻量任务调度器：任务状态 / 依赖 / 排队 / 超时 / 预算（**纯规则，零 LLM / 零 IO**）。

    设计要点（M1-E）：
      - 只处理「可判定」的调度决策：依赖满足即入队、达到并发上限即排队、超时即兜底、超预算即拒；
      - **绝不**调用 LLM（语义审批/冲突/汇总属 ``ManagerAgent``，本类不引用）；
      - 时间源可注入（``time_source``），便于离线单测超时逻辑。
    """

    def __init__(
        self,
        *,
        limits: Optional[SchedulerLimits] = None,
        time_source: Optional[Callable[[], float]] = None,
    ) -> None:
        import time as _time

        self._limits = limits or SchedulerLimits()
        self._now = time_source or _time.monotonic
        self._tasks: dict[int, Subtask] = {}
        self._order: list[int] = []

    @property
    def limits(self) -> SchedulerLimits:
        return self._limits

    # ---------------- 登记 ----------------

    def add(self, subtask: Subtask) -> Subtask:
        """登记一个子任务（校验父子预算与 ID 唯一）。"""
        if subtask.task_id in self._tasks:
            raise _o().ApiError(
                _o().ErrorCode.PARAM_INVALID,
                f"子任务 {subtask.task_id} 已登记",
                http_status=400,
            )
        if subtask.parent_task_id is not None:
            siblings = self.children_of(subtask.parent_task_id)
            if len(siblings) + 1 > self._limits.max_children_per_parent:
                raise _o().ApiError(
                    _o().ErrorCode.PARAM_INVALID,
                    f"父任务 {subtask.parent_task_id} 子任务数超过上限 "
                    f"{self._limits.max_children_per_parent}",
                    http_status=400,
                )
        self._tasks[subtask.task_id] = subtask
        self._order.append(subtask.task_id)
        return subtask

    def add_many(self, subtasks: Sequence[Subtask]) -> list[Subtask]:
        return [self.add(s) for s in subtasks]

    # ---------------- 查询 ----------------

    def get(self, task_id: int) -> Optional[Subtask]:
        return self._tasks.get(task_id)

    def all(self) -> list[Subtask]:
        return [self._tasks[t] for t in self._order]

    def children_of(self, parent_task_id: int) -> list[Subtask]:
        return [t for t in self.all() if t.parent_task_id == parent_task_id]

    def running(self) -> list[Subtask]:
        return [t for t in self.all() if t.status == "running"]

    def running_count(self) -> int:
        return len(self.running())

    def remaining_seconds(self, task_id: int) -> Optional[float]:
        """剩余执行预算（秒）：未登记/未开始返回 ``None``，已耗尽返回 ``0.0``。

        P5/R3：批次执行按「批内最小剩余预算」设 ``wait_for`` 超时，与
        :meth:`tick` 使用同一时间源与同一条 ``task_timeout_seconds`` 规则。
        """
        task = self._tasks.get(task_id)
        if task is None or task.started_at is None:
            return None
        return max(0.0, self._limits.task_timeout_seconds - (self._now() - task.started_at))

    def waiting_subtasks(self) -> list[Subtask]:
        """仍在 ``pending`` 且依赖未满足（且未被阻塞）的任务。"""
        done = {t.task_id for t in self.all() if t.status == "done"}
        return [
            t
            for t in self.all()
            if t.status == "pending" and not set(t.depends_on).issubset(done)
        ]

    def snapshot(self) -> list[dict[str, Any]]:
        """全量快照（供 WS/调试展示多 Agent 并发进度）。"""
        return [
            {
                "task_id": t.task_id,
                "parent_task_id": t.parent_task_id,
                "agent_id": t.agent_id,
                "status": t.status,
                "depends_on": list(t.depends_on),
                "attempts": t.attempts,
                "result": t.result,
                "error": t.error,
            }
            for t in self.all()
        ]

    # ---------------- 就绪 / 排队 ----------------

    def ready(self) -> list[Subtask]:
        """依赖全部满足、可立即执行的 ``pending`` 任务（按登记顺序）。"""
        done = {t.task_id for t in self.all() if t.status == "done"}
        return [
            t
            for t in self.all()
            if t.status == "pending" and set(t.depends_on).issubset(done)
        ]

    def next_batch(self) -> list[Subtask]:
        """取下一批可并行执行的任务（受并发上限与「同一 Agent ≤1」约束）。

        纯规则：① 先传播依赖阻塞；② 按剩余并发额度取就绪任务；
        ③ ``max_concurrent_per_agent`` 限制同一 Agent 并行度（含同批去重）。
        """
        self._propagate_blocks()
        capacity = self._limits.max_concurrent - self.running_count()
        if capacity <= 0:
            return []
        running_agents = {t.agent_id for t in self.running()}
        batch: list[Subtask] = []
        picked_agents = set(running_agents)
        for task in self.ready():
            if len(batch) >= capacity:
                break
            if self._limits.max_concurrent_per_agent <= 0:
                batch.append(task)
                continue
            if task.agent_id in picked_agents:
                continue
            batch.append(task)
            picked_agents.add(task.agent_id)
        return batch

    # ---------------- 状态迁移 ----------------

    def mark_running(self, task_id: int) -> Optional[Subtask]:
        task = self._tasks.get(task_id)
        if task is None or task.is_terminal():
            return task
        task.status = "running"
        task.attempts += 1
        task.started_at = self._now()
        return task

    def mark_done(self, task_id: int, result: str = "") -> Optional[Subtask]:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        task.status = "done"
        task.result = result
        task.finished_at = self._now()
        return task

    def mark_error(self, task_id: int, reason: str = "") -> Optional[Subtask]:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        task.status = "error"
        task.error = reason
        task.finished_at = self._now()
        return task

    def mark_timeout(self, task_id: int) -> Optional[Subtask]:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        task.status = "timeout"
        task.error = task.error or "子任务执行超时"
        task.finished_at = self._now()
        return task

    def mark_cancelled(self, task_id: int) -> Optional[Subtask]:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        task.status = "cancelled"
        task.finished_at = self._now()
        return task

    def tick(self) -> list[int]:
        """超时巡检（纯规则）：把超过 ``task_timeout_seconds`` 的运行中任务转 ``timeout``。

        Returns:
            被判定超时的任务 ID 列表。
        """
        now = self._now()
        timed_out: list[int] = []
        for task in self.running():
            if task.started_at is None:
                continue
            if now - task.started_at > self._limits.task_timeout_seconds:
                self.mark_timeout(task.task_id)
                timed_out.append(task.task_id)
        return timed_out

    # ---------------- 终态判定 ----------------

    def is_finished(self) -> bool:
        """是否所有任务都已到终止态（含依赖阻塞传播）。"""
        self._propagate_blocks()
        return all(t.is_terminal() for t in self.all())

    def has_failure(self) -> bool:
        return any(t.status in FAILED_TASK_STATES for t in self.all())

    # ---------------- 内部：依赖阻塞传播 ----------------

    def _propagate_blocks(self) -> None:
        """依赖方失败 → 下游 ``pending`` 任务标记为 ``error``（阻塞，不再调度）。"""
        changed = True
        while changed:
            changed = False
            failed = {t.task_id for t in self.all() if t.status in FAILED_TASK_STATES}
            for task in self.all():
                if task.status != "pending":
                    continue
                if set(task.depends_on) & failed:
                    task.status = "error"
                    task.error = "上游依赖失败，任务被阻塞"
                    task.finished_at = self._now()
                    changed = True


def _parse_json_object(text: str) -> Optional[dict[str, Any]]:
    """从 LLM 输出中稳健提取一个 JSON 对象（容忍 ```json 包裹与前后噪声）。"""
    import json
    import re

    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


class ManagerAgent:
    """管理者 Agent：仅做**语义审批 / 冲突裁决 / 报告汇总**（复用 ``app.core.llm``）。

    边界（M1-E 已知陷阱②④）：
      - 只在**语义分支**出现（``CommunicationHub`` 的 ESCALATE 分支 / 汇总阶段）；
      - **不逐条重写**消息、不参与规则调度；
      - 模型可注入（``model``），便于单测在不触网、不调真实 LLM 的前提下验证行为。
    """

    def __init__(
        self,
        *,
        model: Any = None,
        model_role: str = "reasoning",
        temperature: float = 0.2,
    ) -> None:
        self._model = model
        self._role = model_role
        self._temperature = temperature
        #: 本次管理者交互是否真实发生了 LLM 调用（供「规则请求零 LLM」证据使用）
        self.used_llm = False

    def _get_model(self) -> Any:
        if self._model is None:
            from app.core.llm import build_chat_model

            self._model = build_chat_model(self._role, temperature=self._temperature)
        return self._model

    async def _ask_json(self, system_prompt: str, user_prompt: str) -> Optional[dict[str, Any]]:
        """单次 LLM 调用并解析 JSON 对象；失败返回 ``None``（由调用方降级）。"""
        from langchain_core.messages import HumanMessage, SystemMessage

        model = self._get_model()
        self.used_llm = True
        result = await _o().ainvoke_with_retry(
            model,
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
            operation_name="管理智能体 LLM 调用",
        )
        content = result.content if hasattr(result, "content") else str(result)
        return _parse_json_object(_o()._message_text(content))

    # ---------------- 1) 语义审批（实现 M1-D Hub 的 ManagerApprover 协议） ----------------

    async def approve(self, *, message: Any) -> Any:
        """对模糊通信请求做语义审批，返回 ``comm.hub.ApprovalResult``。

        仅处理规则引擎无法判定（ESCALATE）的请求；规则请求零 LLM 直达，不经此路径。
        审批失败（LLM 异常/输出非法）时**保守拒绝**，绝不默认放行。
        """
        from app.core.comm.hub import ApprovalResult

        try:
            payload = await self._ask_json(
                _o().APPROVAL_SYSTEM_PROMPT,
                _o().render_approval_user_prompt(message),
            )
        except Exception as exc:  # noqa: BLE001 - 审批失败保守拒绝，不外抛
            logger.warning("管理者语义审批调用失败：%s", type(exc).__name__)
            payload = None

        if not isinstance(payload, dict) or "approved" not in payload:
            return ApprovalResult(
                approved=False,
                reason="管理者审批：未取得有效判定，保守拒绝",
                used_llm=self.used_llm,
            )
        return ApprovalResult(
            approved=bool(payload.get("approved")),
            reason=str(payload.get("reason") or ""),
            used_llm=True,
        )

    # ---------------- 2) 冲突裁决 ----------------

    async def arbitrate(self, *, reports: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """冲突裁决：识别多个 worker 报告间相互矛盾的结论。

        LLM 不可用时降级为**确定性检测**（同一 ``topic`` 出现不同 ``value`` 即冲突），
        保证「不调用 LLM 也能给出可解释结果」且**保留来源**。
        """
        try:
            payload = await self._ask_json(
                _o().ARBITRATE_SYSTEM_PROMPT,
                _o()._reports_to_prompt(reports),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("管理者冲突裁决调用失败，降级为确定性检测：%s", type(exc).__name__)
            payload = None

        if isinstance(payload, dict) and isinstance(payload.get("conflicts"), list):
            return {"conflicts": payload["conflicts"], "used_llm": True}
        return {"conflicts": _detect_conflicts(reports), "used_llm": False}

    # ---------------- 3) 报告汇总 ----------------

    async def aggregate(
        self,
        *,
        reports: Sequence[dict[str, Any]],
        parent_task_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """汇总多个 worker 的结构化报告为父任务结果（**必须保留来源**）。

        返回：
          - ``summary``：汇总摘要；
          - ``conclusions``：结论（每条带 ``sources``）；
          - ``conflicts``：冲突（见 ``arbitrate``）；
          - ``open_issues``：未决问题；
          - ``sources``：逐条报告来源（task_id/agent_id/status）；
          - ``used_llm``：本次汇总是否用到 LLM。
        LLM 不可用时降级为确定性拼接（仍保留来源与冲突检测结果）。
        """
        conflicts = await self.arbitrate(reports=reports)
        sources = _o()._report_sources(reports)

        payload: Optional[dict[str, Any]] = None
        try:
            payload = await self._ask_json(
                _o().AGGREGATE_SYSTEM_PROMPT,
                _o()._reports_to_prompt(reports),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("管理者报告汇总调用失败，降级为确定性汇总：%s", type(exc).__name__)
            payload = None

        if isinstance(payload, dict) and payload.get("summary") is not None:
            return {
                "parent_task_id": parent_task_id,
                "summary": str(payload.get("summary") or ""),
                "conclusions": payload.get("conclusions") or _fallback_conclusions(reports),
                "conflicts": conflicts["conflicts"],
                "open_issues": payload.get("open_issues") or _collect_open_issues(reports),
                "sources": sources,
                "used_llm": bool(conflicts.get("used_llm") or self.used_llm),
            }

        return {
            "parent_task_id": parent_task_id,
            "summary": _fallback_summary(reports, parent_task_id),
            "conclusions": _fallback_conclusions(reports),
            "conflicts": conflicts["conflicts"],
            "open_issues": _collect_open_issues(reports),
            "sources": sources,
            "used_llm": bool(conflicts.get("used_llm")),
        }


def _collect_open_issues(reports: Sequence[dict[str, Any]]) -> list[Any]:
    issues: list[Any] = []
    for r in reports:
        for issue in r.get("open_issues") or []:
            issues.append({"task_id": r.get("task_id"), "issue": issue})
    return issues


def _fallback_conclusions(reports: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """确定性结论降级：把各报告的结论原样带来源汇总（不合并、不臆断）。"""
    conclusions: list[dict[str, Any]] = []
    for r in reports:
        for c in r.get("conclusions") or []:
            conclusions.append({"claim": c, "sources": [r.get("task_id")]})
    return conclusions


def _detect_conflicts(reports: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """确定性冲突检测：同一 ``topic`` 出现不同 ``value``（或报告状态失败）→ 冲突。"""
    by_topic: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []
    for r in reports:
        for c in r.get("conclusions") or []:
            if not isinstance(c, dict) or "topic" not in c:
                continue
            topic = str(c.get("topic"))
            value = c.get("value")
            seen = by_topic.get(topic)
            if seen is None:
                by_topic[topic] = {"value": value, "sources": [r.get("task_id")]}
            elif seen["value"] != value:
                conflicts.append(
                    {
                        "topic": topic,
                        "detail": f"结论不一致：{seen['value']!r} vs {value!r}",
                        "sources": seen["sources"] + [r.get("task_id")],
                    }
                )
    return conflicts


def _fallback_summary(reports: Sequence[dict[str, Any]], parent_task_id: Optional[int]) -> str:
    """确定性汇总降级：逐条列出「来源: 摘要」，不做语义合并（保留来源）。"""
    parts = [
        f"[任务{r.get('task_id')}/Agent{r.get('agent_id')}] {r.get('summary') or r.get('status')}"
        for r in reports
    ]
    header = f"父任务 {parent_task_id} 共 {len(reports)} 份子任务报告：" if parent_task_id is not None else f"共 {len(reports)} 份报告："
    return header + "；".join(parts)


async def manager_node(state: _o().TaskGraphState) -> dict[str, Any]:
    """管理者节点：对 worker 报告做冲突裁决 + 汇总（复用 ``ManagerAgent``，用 LLM）。

    **仅出现于语义分支**（supervisor 汇总阶段）；规则调度路径（``TaskScheduler``）
    绝不经过本节点。产出写入 ``final_output`` / ``aggregation`` 供父任务落库与播报。
    """
    reports = list(state.get("subtask_reports", []) or [])
    manager: ManagerAgent = state.get("manager_agent") or ManagerAgent()
    aggregation = await manager.aggregate(
        reports=reports,
        parent_task_id=state.get("parent_task_id") or state.get("task_id"),
    )
    logger.info(
        "管理者节点完成汇总：reports=%d conflicts=%d used_llm=%s",
        len(reports), len(aggregation.get("conflicts", [])), aggregation.get("used_llm"),
    )
    return {
        "aggregation": aggregation,
        "final_output": aggregation.get("summary", ""),
        "manager_used_llm": bool(aggregation.get("used_llm")),
    }


WorkerRunner = Callable[[Subtask, _o().AgentConfig], Awaitable[dict[str, Any]]]


async def _run_worker_subtask(
    subtask: Subtask,
    agent_config: _o().AgentConfig,
    *,
    user_id: int,
    workspace_path: str,
    command_mode: _o().CommandMode,
    session_id: str = "",
    context_isolated: bool = False,
    tool_allowlist: Optional[Sequence[str]] = None,
    delegate_child: bool = False,
    approval_task_id: Optional[int] = None,
    interactive: bool = True,
    permission_mode: Optional[str] = None,
    token_budget: Optional[int] = None,
    mandate_policy_version: Optional[str] = None,
) -> dict[str, Any]:
    """默认 worker 运行器：用**参数化的单 Agent 图**跑一个子任务。

    WB-8：delegate 子 run 传 ``context_isolated=True``（D3：不写父会话消息/通知/记忆）
    + ``tool_allowlist``（D7：有效工具再收紧）；旧 supervisor 路径默认 False/None，行为不变。

    WB-10 / D7：``delegate_child`` 严格按有效工具集过滤 + 强制策略层；``approval_task_id``
    是许可面板/回执归属的父任务（leader）；``interactive=False``（headless）时 ask 直接
    deny(no_approver)；``permission_mode`` 是已 min 的子 run 生效模式（auto→workspace_write）。

    WB-13：``token_budget`` 写入子 worker state（None = 不限制）。耗尽由既有
    ``_call_llm_for_reply`` 预算护栏中止 → ``budget_exceeded`` → persist error 收口。
    """
    graph = _o().build_worker_graph(thread_namespace=f"worker:{subtask.task_id}")
    state: _o().TaskGraphState = {
        "task_id": subtask.task_id,
        "agent_id": agent_config.id,
        "user_id": user_id,
        "session_id": session_id,
        "command_mode": command_mode,
        "agent_config": agent_config,
        "input_text": subtask.description,
        "workspace_path": workspace_path,
        "conversation_history": [],
        "final_output": "",
        "error": None,
        "parent_task_id": subtask.parent_task_id,
        # WB-7 前置：worker 的 run_id 必须进 state，否则语义事件/状态回调的
        # semantic_key 退化为空 run，重试时 event_id 可能撞车。
        "run_id": subtask.run_id or "",
        "context_isolated": bool(context_isolated),
        "tool_allowlist": [str(code) for code in (tool_allowlist or []) if str(code).strip()],
        # WB-13：子 run token 预算（None = 不限制；旧 supervisor 路径不传，行为不变）。
        "token_budget": int(token_budget) if token_budget else None,
        "tokens_used": 0,
        "budget_warned": False,
        "budget_exceeded": False,
        # WB-10 / D7：子 run 权限收紧（旧 supervisor 默认 delegate_child=False，行为不变）
        "delegate_child": bool(delegate_child),
        "approval_task_id": int(approval_task_id) if approval_task_id else None,
        "interactive": bool(interactive),
        "permission_mode": str(permission_mode or ""),
        # V2-A1：子 run 审批绑定策略版本（缺失时审批 fail-closed）。
        "mandate_policy_version": str(mandate_policy_version or ""),
    }
    config = {
        "configurable": {
            "thread_id": _o()._worker_thread_id(
                user_id,
                agent_config.id,
                subtask.task_id,
                session_id=session_id or None,
            )
        }
    }
    # P5/D4：worker 自己的 run 在整段图执行期间保持心跳（否则 Java 90s 后判失联）；
    # 取消/异常同样在 finally 中停止，避免协程泄漏。
    # R-10P：worker 心跳同时续期该 Agent 的 agent:status（TTL 90s）。
    _o()._start_run_heartbeat_for(
        subtask.task_id,
        subtask.run_id,
        user_id=user_id,
        agent_id=agent_config.id,
    )
    try:
        result = await graph.ainvoke(state, config=config)
    finally:
        _o()._stop_run_heartbeat(subtask.task_id)
    result = result or {}
    return {
        "task_id": subtask.task_id,
        "agent_id": agent_config.id,
        "output": result.get("final_output") or "",
        "error": result.get("error"),
        # WB-8 / D4：供 delegate 结果收集 artifacts/usage/evidence（supervisor 汇总忽略多余键）
        "tool_trace": list(result.get("tool_trace") or []),
        "tokens_used": int(result.get("tokens_used") or 0),
        "verification_blockers": list(result.get("verification_blockers") or []),
        "budget_exceeded": bool(result.get("budget_exceeded")),
        # WB-13：供 delegate D4 usage 核对（预算上限与是否耗尽）
        "token_budget": int(token_budget) if token_budget else None,
    }


async def _persist_subtask_status(subtask: Subtask) -> None:
    """回调 Java 更新子任务状态（best-effort）。

    子任务行由 Java 依 ``Subtask.to_descriptor()``（含 ``parent_task_id``）落库；
    本函数只发既有 ``PUT /api/v1/callback/tasks/{task_id}/status`` 状态更新。
    """
    try:
        from app.services.java_callback import get_java_callback_client

        client = get_java_callback_client()
        await client.report_task_status(
            subtask.task_id,
            status=_CONTRACT_TASK_STATUS.get(subtask.status, "executing"),
            result_summary=(subtask.result or subtask.error or "")[:200] or None,
            run_id=subtask.run_id,
        )
    except Exception as exc:  # noqa: BLE001 - 状态回调 best-effort，失败不阻断闭环
        logger.debug(
            "子任务状态回调失败：task_id=%s status=%s error=%s",
            subtask.task_id, subtask.status, type(exc).__name__,
        )


async def _emit_worker_status(
    *,
    user_id: int,
    subtask: Subtask,
    agent_config: Optional[_o().AgentConfig],
    status: Any,
    message: str,
) -> None:
    """推送某 worker 的 ``agent_status``（多 Agent 状态 WS 可见；best-effort）。"""
    if agent_config is None:
        return
    try:
        from app.core.state import set_agent_status

        await set_agent_status(
            user_id=user_id,
            agent_id=agent_config.id,
            agent_name=agent_config.name,
            status=status,
            task_id=subtask.task_id,
            message=message,
        )
    except Exception as exc:  # noqa: BLE001 - 状态推送 best-effort
        logger.debug("worker 状态推送失败：task_id=%s error=%s", subtask.task_id, type(exc).__name__)


async def _best_effort_await(coro: Awaitable[Any]) -> None:
    """取消收尾专用：回调失败（含再次取消）只记日志，不阻断其余收尾。"""
    try:
        await coro
    except (asyncio.CancelledError, Exception) as exc:  # noqa: BLE001
        logger.debug("supervisor 取消收尾回调失败：%s", type(exc).__name__)


async def _finalize_supervisor_cancelled(
    *,
    parent_task_id: int,
    run_id: Optional[str],
    scheduler: _o().TaskScheduler,
    agent_configs: Mapping[int, _o().AgentConfig],
    user_id: int,
    registry: Any,
    report_status: bool,
) -> None:
    """父任务被 stop 的收尾（P5/R3）：未终态子任务转 ``cancelled`` + 逐项回调，
    再给父任务写 ``cancelled`` 终态回调；全部 best-effort，不阻断取消传播。
    """
    for task in scheduler.all():
        if task.is_terminal():
            continue
        scheduler.mark_cancelled(task.task_id)
        registry.update_status(task.task_id, task.status)
        if report_status:
            await _best_effort_await(_persist_subtask_status(task))
        await _best_effort_await(
            _emit_worker_status(
                user_id=user_id,
                subtask=task,
                agent_config=agent_configs.get(task.agent_id),
                status="done",
                message="子任务已停止",
            )
        )
        registry.unregister(task.task_id)
    if report_status:
        await _best_effort_await(
            _report_parent_status(parent_task_id, "cancelled", {}, run_id=run_id)
        )


def _batch_timeout_seconds(
    scheduler: _o().TaskScheduler, batch: Sequence[Subtask]
) -> Optional[float]:
    """一批子任务的剩余执行预算（取批内最小值）；无法判定时返回 ``None``（无超时）。"""
    known = [
        remaining
        for remaining in (scheduler.remaining_seconds(st.task_id) for st in batch)
        if remaining is not None
    ]
    return min(known) if known else None


async def run_supervisor_task(
    *,
    parent_task_id: int,
    user_id: int,
    workspace_path: str,
    subtasks: Sequence[Subtask],
    agent_configs: Mapping[int, _o().AgentConfig],
    command_mode: _o().CommandMode = "goal",
    scheduler: Optional[_o().TaskScheduler] = None,
    manager: Optional[ManagerAgent] = None,
    worker_runner: Optional[WorkerRunner] = None,
    registry: Optional[Any] = None,
    report_status: bool = True,
    session_id: str = "",
    run_id: Optional[str] = None,
    context_isolated: bool = False,
    tool_allowlist: Optional[Sequence[str]] = None,
    delegate_child: bool = False,
    approval_task_id: Optional[int] = None,
    interactive: bool = True,
    permission_mode: Optional[str] = None,
    report_parent_status: Optional[bool] = None,
    token_budget: Optional[int] = None,
    mandate_policy_version: Optional[str] = None,
) -> dict[str, Any]:
    """多 Agent 编排入口：调度器排程 → 并行 worker（参数化单 Agent 图）→ 管理者汇总。

    分层职责（严格）：
      1. **调度（纯规则）**：``TaskScheduler`` 负责依赖/排队/并发/超时/预算，**零 LLM**；
      2. **执行（worker）**：每个子任务跑一份参数化单 Agent 图，携带 ``parent_task_id``；
      3. **汇总（语义）**：全部完成后由 ``ManagerAgent`` 做冲突裁决 + 报告汇总（**唯一 LLM 分支**）。

    P5/R3：父任务登记进 ``_running_tasks`` / ``_task_handles``，``stop_task`` 可级联
    取消父与所有子 worker 句柄；批次执行带「批内最小剩余预算」超时，超时子任务
    取消并回调 ``error``（带 ``run_id``），其余结果继续汇总。

    Args:
        worker_runner: worker 运行器（默认跑参数化单 Agent 图）；单测可注入假运行器。
        manager: 管理者（默认 ``ManagerAgent()``）；传 ``None`` 则跳过语义汇总（纯调度）。
        registry: 运行中任务注册表（默认进程内单例）；用于多 Agent 并发可见性。
        report_status: 是否回调 Java 更新子任务状态（单测可关闭）。
        run_id: 父任务在 Java ``task_runs`` 的 run（P5/D4）；为空时维持旧行为（无心跳/空 run_id）。
        context_isolated: WB-8：子 worker 使用隔离子 run 语义（D3）；旧 supervisor 默认 False。
        tool_allowlist: WB-8：子 worker 的有效工具白名单（D7 只收紧）；None = 不额外收紧。
        delegate_child/approval_task_id/interactive/permission_mode: WB-10：delegate 子 run
            的权限收紧（严格 allowlist / leader 审批归属 / headless 判定 / 生效模式）；
            旧 supervisor 默认 False/None/True/None，行为不变。
        report_parent_status: 是否回调“父任务”终态；None = 跟随 ``report_status``（旧行为）。
            delegate 同步执行时父任务仍在运行，必须传 False，避免把父任务提前收口。
        token_budget: WB-13：子任务 token 预算（None = 不限制）；仅 delegate 同步单子任务
            路径传入，旧 supervisor 调用不传，行为不变。耗尽时按 ``error`` 收口（不置 done）。
    """
    from app.core.state import get_running_task_registry

    scheduler = scheduler or _o().TaskScheduler()
    scheduler.add_many(subtasks)
    registry = registry or get_running_task_registry()

    if worker_runner is None:

        async def _default_runner(st: Subtask, cfg: _o().AgentConfig) -> dict[str, Any]:
            return await _run_worker_subtask(
                st, cfg,
                user_id=user_id,
                workspace_path=workspace_path,
                command_mode=command_mode,
                session_id=session_id,
                context_isolated=context_isolated,
                tool_allowlist=tool_allowlist,
                delegate_child=delegate_child,
                approval_task_id=approval_task_id,
                interactive=interactive,
                permission_mode=permission_mode,
                token_budget=token_budget,
                # V2-A1：审批绑定策略版本随子 run 传递（缺失时审批 fail-closed）。
                mandate_policy_version=mandate_policy_version,
            )

        runner: WorkerRunner = _default_runner
    else:
        runner = worker_runner

    # P5/R3：父任务登记进运行态与句柄表，使 ``stop_task`` 能命中 supervisor
    # （此前父任务不在 ``_running_tasks`` → stop 一律 404）；子任务 ID 一并记录，
    # 供 stop 级联取消 worker 句柄与 run 心跳。
    ctx = _o().TaskRunContext(
        task_id=parent_task_id,
        agent_id=0,  # supervisor 无单一 Agent；0 不与真实 Agent 冲突
        user_id=user_id,
        command_mode=command_mode,
        workspace_path=workspace_path,
        input_text="",
        agent_config=_o().AgentConfig(id=0, name="管理者"),
        session_id=session_id,
        run_id=run_id or "",
        is_supervisor=True,
    )
    ctx.child_task_ids.update(st.task_id for st in subtasks)
    _o()._running_tasks[parent_task_id] = ctx
    # P5/D4：父 run 心跳覆盖整段编排（子任务与汇总都可能超过 Java 90s 失联阈值）。
    _o()._start_run_heartbeat_for(parent_task_id, run_id)
    parent_handle = asyncio.current_task()
    if parent_handle is not None:
        _o()._task_handles[parent_task_id] = parent_handle

    reports: list[dict[str, Any]] = []

    try:
        for st in subtasks:
            registry.register(
                task_id=st.task_id,
                parent_task_id=st.parent_task_id,
                agent_id=st.agent_id,
                user_id=user_id,
                status="pending",
            )

        while not scheduler.is_finished():
            # ① 超时巡检（纯规则，先于任何语义判断）
            for task_id in scheduler.tick():
                task = scheduler.get(task_id)
                if task is not None:
                    reports.append(_o()._build_subtask_report(task))
                    registry.update_status(task_id, task.status)
                    if report_status:
                        await _persist_subtask_status(task)
                    await _emit_worker_status(
                        user_id=user_id, subtask=task,
                        agent_config=agent_configs.get(task.agent_id),
                        status="error", message="子任务执行超时",
                    )
                    registry.unregister(task_id)

            batch = scheduler.next_batch()
            if not batch:
                break  # 无可调度任务（依赖阻塞或达到终态）

            # ② 置 running + 推送多 Agent 状态
            for st in batch:
                scheduler.mark_running(st.task_id)
                registry.update_status(st.task_id, "running")
                if report_status:
                    await _persist_subtask_status(st)
                await _emit_worker_status(
                    user_id=user_id, subtask=st,
                    agent_config=agent_configs.get(st.agent_id),
                    status="running", message="子任务开始执行",
                )

            # ③ 并行执行（≥2 子任务可同时跑）
            # P5/R3：显式持有每个子任务协程句柄（供 stop 级联取消），并给整批加
            # 「批内最小剩余预算」超时；worker 挂死时不再让批次无限等待
            # （否则父/子 run 心跳持续上报，Java 永远判不出失联）。
            handles: list[asyncio.Task[dict[str, Any]]] = []
            for st in batch:
                child_handle = asyncio.create_task(
                    _run_single(runner, st, agent_configs.get(st.agent_id))
                )
                handles.append(child_handle)
                _o()._task_handles[st.task_id] = child_handle

            timed_out = False
            try:
                results = await asyncio.wait_for(
                    asyncio.gather(*handles, return_exceptions=True),
                    timeout=_batch_timeout_seconds(scheduler, batch),
                )
            except asyncio.TimeoutError:
                # wait_for 已取消整批：已完成的结果保留并继续汇总，
                # 未完成/被取消的子任务在下方统一转 ``timeout``。
                timed_out = True
                results = await asyncio.gather(*handles, return_exceptions=True)
            except asyncio.CancelledError:
                for child_handle in handles:
                    child_handle.cancel()
                await asyncio.gather(*handles, return_exceptions=True)
                raise
            finally:
                for st in batch:
                    _o()._task_handles.pop(st.task_id, None)
                    _o()._stop_run_heartbeat(st.task_id)

            for st, res in zip(batch, results):
                if isinstance(res, dict):
                    runner_result: Optional[dict[str, Any]] = res
                    # WB-13：完成闸——预算耗尽/写后校验阻断的 worker **不得**记为 done；
                    # 走与异常相同的 error 收口（子任务状态/回调均为 error，不伪造 done）。
                    if bool(res.get("budget_exceeded")):
                        scheduler.mark_error(st.task_id, "budget_exceeded")
                    elif res.get("verification_blockers"):
                        scheduler.mark_error(st.task_id, "verification_blockers")
                    elif res.get("error"):
                        scheduler.mark_error(st.task_id, str(res.get("error")))
                    else:
                        scheduler.mark_done(st.task_id, result=str(res.get("output") or ""))
                else:
                    runner_result = None
                    if timed_out and isinstance(res, asyncio.CancelledError):
                        scheduler.mark_timeout(st.task_id)
                    else:
                        scheduler.mark_error(st.task_id, str(res) or type(res).__name__)
                task = scheduler.get(st.task_id)
                assert task is not None
                reports.append(_o()._build_subtask_report(task, runner_result=runner_result))
                registry.update_status(st.task_id, task.status)
                if report_status:
                    await _persist_subtask_status(task)
                if task.status == "done":
                    ws_status, ws_message = "done", "子任务完成"
                elif task.status == "timeout":
                    ws_status, ws_message = "error", "子任务执行超时"
                else:
                    ws_status, ws_message = "error", "子任务失败"
                await _emit_worker_status(
                    user_id=user_id, subtask=task,
                    agent_config=agent_configs.get(task.agent_id),
                    status=ws_status, message=ws_message,
                )
                registry.unregister(st.task_id)

        # ④ 汇总（语义分支）：仅在配置了管理者且存在报告时触发
        aggregation: dict[str, Any] = {}
        if manager is not None and reports:
            aggregation = await manager.aggregate(reports=reports, parent_task_id=parent_task_id)

        final_status = "error" if scheduler.has_failure() else "done"
        # WB-8：delegate 同步执行时父任务仍在运行，不能回写父任务终态（report_parent_status=False）。
        if report_status and (report_parent_status is None or report_parent_status):
            await _report_parent_status(parent_task_id, final_status, aggregation, run_id=run_id)

        return {
            "parent_task_id": parent_task_id,
            "status": final_status,
            "subtasks": scheduler.snapshot(),
            "reports": reports,
            "aggregation": aggregation,
            "used_llm": bool(aggregation.get("used_llm")),
        }
    except asyncio.CancelledError:
        # P5/R3：stop 命中父任务 → 已终态子任务保留结果，其余转 cancelled 并回调；
        # 收尾后正常返回（吞掉本次 stop 引发的取消），避免 stop 变成调用方异常。
        if not ctx.cancelled:
            raise
        await _finalize_supervisor_cancelled(
            parent_task_id=parent_task_id,
            run_id=run_id,
            scheduler=scheduler,
            agent_configs=agent_configs,
            user_id=user_id,
            registry=registry,
            report_status=report_status,
        )
        logger.info("supervisor 编排已停止：parent_task_id=%s", parent_task_id)
        return {
            "parent_task_id": parent_task_id,
            "status": "cancelled",
            "subtasks": scheduler.snapshot(),
            "reports": reports,
            "aggregation": {},
            "used_llm": False,
        }
    finally:
        # 清理路径统一：父/子句柄、run 心跳、运行态注册表在此收口（正常/超时/停止一致）。
        _o()._task_handles.pop(parent_task_id, None)
        _o()._stop_run_heartbeat(parent_task_id)
        _o()._running_tasks.pop(parent_task_id, None)
        await _o()._release_task_claim(parent_task_id)
        _o()._revoked_mandates.pop(parent_task_id, None)
        for st in subtasks:
            _o()._task_handles.pop(st.task_id, None)
            _o()._stop_run_heartbeat(st.task_id)
            registry.unregister(st.task_id)


async def run_supervisor_request(payload: _o().SupervisorTaskRequest) -> dict[str, Any]:
    """多 Agent 编排入口（HTTP 内部端点）—— 由 ``SupervisorTaskRequest`` 触发。

    M1-H 阻塞 A 修复：把 ``run_supervisor_task`` 接入真实 HTTP 链路。
    - 据各 ``agent_config.workspace_id`` 登记工作区（阻塞 C，worker 亦纳入隔离判定）；
    - 校验每个子任务均有对应 ``agent_config``（缺配置直接 400，不用错 Agent）；
    - 子任务行（``parent_task_id`` 非空）已由 Java 落库，此处仅据其 ``task_id`` 执行；
    - 汇总阶段由 ``ManagerAgent`` 产出（保留来源），并回调更新父/子任务状态。
    """
    configs: dict[int, _o().AgentConfig] = {}
    for cfg in payload.agent_configs:
        configs[cfg.id] = cfg
        _o()._register_agent_workspace(cfg.id, cfg.workspace_id)

    subtasks: list[Subtask] = []
    for item in payload.subtasks:
        if item.agent_id not in configs:
            raise _o().ApiError(
                _o().ErrorCode.PARAM_INVALID,
                f"子任务 {item.task_id} 的 Agent {item.agent_id} 未提供 agent_config",
                http_status=400,
            )
        subtasks.append(
            Subtask(
                task_id=item.task_id,
                agent_id=item.agent_id,
                description=item.description,
                run_id=item.run_id,
                parent_task_id=(
                    item.parent_task_id
                    if item.parent_task_id is not None
                    else payload.parent_task_id
                ),
                depends_on=tuple(item.depends_on),
                workspace_id=item.workspace_id,
                command_mode=item.command_mode,
            )
        )

    return await _o().run_supervisor_task(
        parent_task_id=payload.parent_task_id,
        user_id=payload.user_id,
        workspace_path=payload.workspace_path,
        subtasks=subtasks,
        agent_configs=configs,
        command_mode=payload.command_mode,
        manager=ManagerAgent(),
        report_status=payload.report_status,
        session_id=payload.session_id or "",
        run_id=payload.run_id,
    )


def _validate_delegate_child_mandate(
    *,
    mandate: Optional[Mapping[str, Any]],
    tool_allowlist: Optional[Sequence[str]],
    workspace_path: str,
) -> list[str]:
    """校验 Java 签发的子 Mandate（WB-10 / D7，fail-closed），返回有效工具集。

    设计 §8.6：子 Mandate 未在 Python 校验 → WB-10 在子 run 启动前补上。
    有效工具 = 派发 ``tool_allowlist`` ∩ ``mandate.allowed_tools``（双保险，只收紧）；
    空交集/通配/工作区不一致/缺版本一律拒绝，不创建子 run 执行。

    Raises:
        ApiError: FORBIDDEN（授权缺失/非法），调用方负责收口子任务终态。
    """

    def _invalid(reason: str) -> _o().ApiError:
        return _o().ApiError(_o().ErrorCode.FORBIDDEN, f"子 run 授权无效：{reason}", http_status=403)

    if not isinstance(mandate, Mapping):
        raise _invalid("缺少 mandate 引用")
    try:
        mandate_id = int(mandate.get("mandate_id") or 0)
    except (TypeError, ValueError):
        raise _invalid("mandate_id 非法")
    if mandate_id <= 0:
        raise _invalid("mandate_id 非法")
    if not str(mandate.get("policy_version") or "").strip():
        raise _invalid("policy_version 缺失")
    allowed_raw = mandate.get("allowed_tools")
    if not isinstance(allowed_raw, (list, tuple)) or not allowed_raw:
        raise _invalid("allowed_tools 为空")
    allowed = {str(code).strip() for code in allowed_raw if str(code).strip()}
    if not allowed or "*" in allowed:
        raise _invalid("allowed_tools 非法（空/通配）")
    mandate_workspace = mandate.get("workspace_path")
    if mandate_workspace is not None and str(mandate_workspace) != str(workspace_path or ""):
        raise _invalid("workspace_path 与子 run 不一致")
    allow = {str(code).strip() for code in (tool_allowlist or []) if str(code).strip()}
    effective = sorted(allowed & allow)
    if not effective:
        raise _invalid("有效工具交集为空（permission_widening）")
    return effective


def _delegate_preflight_failure(
    *,
    agent_run_id: str,
    task_id: int,
    parent_task_id: int,
    agent_id: int,
    status: str,
    reason_code: str,
    message: str,
    isolation: str = "shared",
    worktree: Optional[Mapping[str, Any]] = None,
    conflicts: Optional[Sequence[Mapping[str, Any]]] = None,
) -> dict[str, Any]:
    """子 run **执行前**被拒绝/失败时的 D4 结果（WB-11：worktree/作用域失败不静默降级）。

    与正常结果同形；``diff.available=False + reason=reason_code`` 明确「没有可评审的
    产物」，``worktree.created=False`` 表示未创建或已回滚，父 Agent 不得假设已共享执行。
    """
    from app.schemas.delegate import SUMMARY_MAX_BYTES, truncate_utf8

    text = truncate_utf8(str(message or reason_code), SUMMARY_MAX_BYTES)
    raw_message = str(message or reason_code)
    return {
        "agent_run_id": agent_run_id,
        "task_id": task_id,
        "parent_task_id": parent_task_id,
        "agent_id": agent_id,
        "status": status,
        "summary": text,
        "artifacts": [],
        "diff": {"available": False, "reason": reason_code},
        "checkpoint_refs": [{"unavailable": True, "reason": "wb8_ephemeral_checkpointer"}],
        "conflicts": [dict(item) for item in (conflicts or [])],
        "usage": {"tokens_used": 0, "duration_ms": 0, "is_estimated": True},
        "error": {
            "code": reason_code,
            "message_chars": len(raw_message),
            "message_sha256": hashlib.sha256(raw_message.encode("utf-8")).hexdigest(),
            "retryable": False,
        },
        "open_issues": [raw_message],
        "evidence": [
            {"kind": "task", "task_id": task_id},
            {"kind": "agent_run", "agent_run_id": agent_run_id},
        ],
        "isolation": isolation,
        "worktree": dict(worktree or {"requested": isolation == "worktree", "created": False}),
    }


async def run_delegate_child(
    *,
    agent_run_id: str,
    task_id: int,
    parent_task_id: int,
    agent_id: int,
    role: str = "",
    prompt: str,
    agent_config_payload: Any,
    workspace_path: str,
    user_id: int,
    tool_allowlist: Optional[Sequence[str]] = None,
    context_isolated: bool = True,
    mandate: Optional[Mapping[str, Any]] = None,
    permission_mode: Optional[str] = None,
    interactive: bool = True,
    isolation: str = "shared",
    write_scope: Optional[Mapping[str, Any]] = None,
    worktree_root: Optional[str] = None,
    base_ref: Optional[str] = None,
    token_budget: Optional[int] = None,
) -> dict[str, Any]:
    """同步执行一个 delegate 子 run（WB-8），返回 D4 结果（``agent_run_result_v1``）。

    执行复用既有 ``run_supervisor_task`` 的**单子任务批次**（不复制调度器）：
      - 子 worker 就是参数化单 Agent 图（``_run_worker_subtask``）；
      - ``context_isolated=True`` → D3：子 state 空历史，不写父会话消息/通知/TTS/记忆；
      - ``tool_allowlist`` → D7：有效工具再收紧（父 mandate ∩ 子技能 ∩ allowlist 已由 Java 算好）；
      - ``report_parent_status=False``：父任务仍在运行，绝不回写父任务终态；
      - 600s 子超时由 ``SchedulerLimits.task_timeout_seconds`` 兜底；父取消 → ``CancelledError``
        → 子任务按 ``cancelled`` 收口后原样上抛（不吞取消）。

    WB-10 / D7（只收紧）：
      - ``mandate``（Java 签发结果）执行前复核，有效工具 = allowlist ∩ mandate.tools，空即拒绝；
      - ``permission_mode`` 与父全局模式取 min（auto→workspace_write），ask 走父任务（leader）
        批准通道；``interactive=False``（headless）时 ask 直接 deny(no_approver)。

    WB-11 / D6（additive，默认 shared 零差异）：
      - ``isolation="worktree"`` → 在父工作区外创建独立 worktree/branch，子 worker 的
        ``workspace_path`` 指向该目录；创建失败直接 error 收口（不静默共享）；
      - ``write_scope`` → 进程内 unique-writer；与运行中作用域重叠即 ``blocked``
        （``workspace_conflict``），只读子 run 不占用；
      - 结果追加 ``isolation/worktree/diff`` 引用；**不自动合并**，worktree 保留待评审。

    WB-13（子预算）：
      - ``token_budget`` 写入子 worker state，由既有 LLM 预算护栏执行；耗尽 →
        ``budget_exceeded`` → 既有 error 收口（D4 ``status=error``，绝不返回 done）；
      - 派发侧（Java）按「父剩余 = 父预算 − 父 llm_usage − 已分配子预算」分配；
        首版**不回收**未使用预算：子任务行上的 ``token_budget`` 永久占用父额度，
        子结束不返还余额（报告注明该保守策略）。

    Returns:
        D4 结果 dict（含 ``agent_run_id/task_id/parent_task_id/agent_id/status/summary/
        artifacts/diff/checkpoint_refs/conflicts/usage/error/open_issues/evidence``）。
    """
    from app.schemas.delegate import SUMMARY_MAX_BYTES, truncate_utf8
    from app.schemas.internal import AgentConfig

    try:
        config = AgentConfig.model_validate(agent_config_payload or {})
    except Exception as exc:  # noqa: BLE001 - 配置非法 → 子任务 error 收口，不静默
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="error",
            message=f"子 Agent 配置非法：{type(exc).__name__}",
        )
        raise
    if config.id != agent_id:
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="error",
            message="子 Agent 配置与 agent_id 不一致",
        )
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID,
            f"子任务 {task_id} 的 Agent 配置不匹配（{config.id} != {agent_id}）",
            http_status=400,
        )

    # WB-13：子预算必须是正整数（None = 不限制）；非法直接收口，不进入执行。
    if token_budget is not None:
        try:
            token_budget = int(token_budget)
        except (TypeError, ValueError):
            token_budget = 0
        if token_budget <= 0:
            await _finalize_delegate_terminal(
                task_id=task_id, run_id=agent_run_id, status="error",
                message="子任务 token_budget 必须为正整数",
            )
            raise _o().ApiError(
                _o().ErrorCode.PARAM_INVALID, "子任务 token_budget 必须为正整数", http_status=400
            )

    # WB-10：子 Mandate 执行前复核 + 有效工具双保险（不满足直接收口 error，fail-closed）。
    try:
        effective_tools = _validate_delegate_child_mandate(
            mandate=mandate, tool_allowlist=tool_allowlist, workspace_path=workspace_path,
        )
    except _o().ApiError as exc:
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="error", message=exc.message,
        )
        raise

    # WB-10：生效模式 = min(父全局, 请求)；auto→workspace_write；非法配置 fail-closed。
    from app.safety.permission_policy import PolicyError, min_mode  # noqa: WPS433

    try:
        effective_mode = min_mode(
            getattr(_o().settings, "ag_permission_mode", "workspace_write"), permission_mode
        ).value
    except PolicyError as exc:
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="error",
            message=f"子 run 权限模式非法：{type(exc).__name__}",
        )
        raise _o().ApiError(_o().ErrorCode.FORBIDDEN, "子 run 权限模式非法", http_status=403) from exc

    # ---- WB-11 / D6：worktree 隔离 + unique-writer（additive；默认 shared 不改行为）----
    isolation_mode = str(isolation or "shared").strip().lower() or "shared"
    if isolation_mode not in ("shared", "worktree"):
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="error",
            message="isolation 非法（仅 shared/worktree）",
        )
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID, "isolation 非法（仅 shared/worktree）", http_status=400
        )

    scope = None
    if write_scope is not None:
        from app.workspace.write_scope import ScopeValidationError, WriteScope  # noqa: WPS433

        try:
            scope = WriteScope.from_raw(write_scope)
        except ScopeValidationError as exc:
            await _finalize_delegate_terminal(
                task_id=task_id, run_id=agent_run_id, status="error",
                message=f"写作用域非法：{exc.message}",
            )
            return _delegate_preflight_failure(
                agent_run_id=agent_run_id, task_id=task_id, parent_task_id=parent_task_id,
                agent_id=agent_id, status="error", reason_code=exc.reason_code,
                message=exc.message, isolation=isolation_mode,
            )

    execution_workspace = workspace_path
    worktree_manager = None
    worktree_info = None
    if isolation_mode == "worktree":
        if not bool(getattr(_o().settings, "ag_subagent_worktree_enabled", False)):
            message = "worktree 隔离开关未开启（ag_subagent_worktree_enabled=false）"
            await _finalize_delegate_terminal(
                task_id=task_id, run_id=agent_run_id, status="error", message=message,
            )
            return _delegate_preflight_failure(
                agent_run_id=agent_run_id, task_id=task_id, parent_task_id=parent_task_id,
                agent_id=agent_id, status="error", reason_code="worktree_disabled",
                message=message, isolation=isolation_mode,
            )
        if effective_mode == "read_only":
            message = "只读子 run 不使用 worktree（只读共享父工作区）"
            await _finalize_delegate_terminal(
                task_id=task_id, run_id=agent_run_id, status="error", message=message,
            )
            return _delegate_preflight_failure(
                agent_run_id=agent_run_id, task_id=task_id, parent_task_id=parent_task_id,
                agent_id=agent_id, status="error", reason_code="invalid_request",
                message=message, isolation=isolation_mode,
            )
        from app.workspace.worktrees import WorktreeError, WorktreeManager  # noqa: WPS433

        try:
            worktree_manager = WorktreeManager(workspace_path, root=worktree_root)
            worktree_info = worktree_manager.create(
                parent_task_id=parent_task_id,
                child_task_id=task_id,
                run_id=agent_run_id,
                base_ref=base_ref,
            )
        except WorktreeError as exc:
            await _finalize_delegate_terminal(
                task_id=task_id, run_id=agent_run_id, status="error",
                message=f"worktree 创建失败：{exc.reason_code}",
            )
            return _delegate_preflight_failure(
                agent_run_id=agent_run_id, task_id=task_id, parent_task_id=parent_task_id,
                agent_id=agent_id, status="error", reason_code=exc.reason_code,
                message=exc.message, isolation=isolation_mode,
                worktree={"requested": True, "created": False},
            )
        execution_workspace = worktree_info.path

    lease = None
    scope_ignored_readonly = False
    if scope is not None:
        if effective_mode == "read_only":
            # §7.4：只读子 run 不占写作用域（也不得创建 worktree）。
            scope_ignored_readonly = True
            logger.info("只读子 run 声明 write_scope 已忽略：task_id=%s", task_id)
        else:
            from app.workspace.write_scope import (  # noqa: WPS433
                ScopeConflictError,
                get_unique_writer,
            )

            try:
                lease = get_unique_writer().acquire(
                    run_key=f"task:{task_id}",
                    task_id=task_id,
                    run_id=agent_run_id,
                    scope=scope,
                )
            except ScopeConflictError as exc:
                # 未开始执行：worktree 是本卡刚创建的，可安全回滚（不算删除评审现场）。
                cleanup_failed = False
                if worktree_manager is not None and worktree_info is not None:
                    try:
                        worktree_manager.remove(
                            worktree_info.path, force=True, delete_branch=True
                        )
                    except WorktreeError as cleanup_exc:
                        cleanup_failed = True
                        logger.warning(
                            "workspace_conflict 后 worktree 回滚失败（保留现场）：%s",
                            cleanup_exc.reason_code,
                        )
                await _finalize_delegate_terminal(
                    task_id=task_id, run_id=agent_run_id, status="error",
                    message="写作用域冲突（workspace_conflict）",
                )
                worktree_ref: dict[str, Any] = {
                    "requested": isolation_mode == "worktree",
                    "created": False,
                }
                if cleanup_failed and worktree_info is not None:
                    worktree_ref.update(
                        {
                            "created": True,
                            "retained": True,
                            "cleanup_failed": True,
                            "path": worktree_info.path,
                            "branch": worktree_info.branch,
                        }
                    )
                return _delegate_preflight_failure(
                    agent_run_id=agent_run_id, task_id=task_id, parent_task_id=parent_task_id,
                    agent_id=agent_id, status="blocked", reason_code="workspace_conflict",
                    message=exc.message, isolation=isolation_mode,
                    worktree=worktree_ref,
                    conflicts=exc.conflicts,
                )

    subtask = Subtask(
        task_id=task_id,
        agent_id=agent_id,
        description=prompt,
        parent_task_id=parent_task_id,
        run_id=agent_run_id,
        command_mode="goal",
    )
    started = _o().time.perf_counter()
    try:
        outcome = await _o().run_supervisor_task(
            parent_task_id=task_id,
            user_id=user_id,
            # WB-11：worktree 子 run 只在独立目录内执行；shared 与 WB-8 完全一致。
            workspace_path=execution_workspace,
            subtasks=[subtask],
            agent_configs={agent_id: config},
            # 子 run 不做父级语义汇总；父 Agent 自己汇总（manager-as-tools，D2）。
            manager=None,
            report_status=True,
            # 隔离：不把父 session 传给 worker（否则 conversation/memory 会落父会话）。
            session_id="",
            run_id=agent_run_id,
            context_isolated=context_isolated,
            tool_allowlist=effective_tools,
            delegate_child=True,
            approval_task_id=parent_task_id,
            interactive=interactive,
            permission_mode=effective_mode,
            report_parent_status=False,
            # WB-13：子 run 预算（None = 不限制）→ 子 worker state；耗尽走 error 收口。
            token_budget=token_budget,
            # V2-A1：审批与父 mandate 的策略版本绑定（缺失时子 run 审批 fail-closed）。
            mandate_policy_version=str((mandate or {}).get("policy_version") or ""),
        )
    except asyncio.CancelledError:
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="cancelled",
            message="子任务已随父任务取消",
        )
        raise
    except Exception as exc:  # noqa: BLE001 - 子任务收口 error 后再上抛（不掩盖调用方错误）
        await _finalize_delegate_terminal(
            task_id=task_id, run_id=agent_run_id, status="error",
            message=f"子任务执行异常：{type(exc).__name__}",
        )
        raise
    finally:
        # WB-11：终态即释放写作用域（done/error/cancelled/timeout 统一走这里），release 幂等。
        if lease is not None:
            lease.release()
    duration_ms = int((_o().time.perf_counter() - started) * 1000)

    snapshot = (outcome.get("subtasks") or [{}])[0] or {}
    status = str(snapshot.get("status") or "error")
    if status not in ("done", "error", "cancelled", "timeout", "blocked"):
        status = "error"
    reports = outcome.get("reports") or [{}]
    report = reports[0] if reports else {}
    # WB-13：完成闸兜底——预算耗尽/写后校验阻断不得以 done 返回（即便调度层误置 done）。
    budget_exceeded = bool(report.get("budget_exceeded") or snapshot.get("budget_exceeded"))
    completion_blocked = bool(report.get("verification_blockers"))
    if status == "done" and (budget_exceeded or completion_blocked):
        status = "error"
    output = str(snapshot.get("result") or "")
    error_text = str(snapshot.get("error") or "")
    if budget_exceeded and not error_text:
        error_text = "子 run token 预算已用尽（budget_exceeded）"
    if completion_blocked and not error_text:
        error_text = "子 run 写后校验未闭环（verification_blocked）"
    summary = truncate_utf8(
        output or str(report.get("summary") or "") or error_text, SUMMARY_MAX_BYTES
    )

    tool_trace = list(report.get("tool_trace") or [])
    artifacts: list[dict[str, Any]] = []
    for item in tool_trace:
        if item.get("tool") == "file_write" and item.get("ok"):
            data = item.get("data") or {}
            artifacts.append(
                {
                    "type": "file",
                    "path": data.get("path"),
                    "size_bytes": data.get("size"),
                    "source_tool": "file_write",
                }
            )
    evidence: list[dict[str, Any]] = [
        {"kind": "task", "task_id": task_id},
        {"kind": "agent_run", "agent_run_id": agent_run_id},
    ]
    for item in tool_trace[:20]:
        evidence.append(
            {
                "kind": "tool_call",
                "tool": item.get("tool"),
                "ok": bool(item.get("ok")),
                "elapsed_ms": item.get("elapsed_ms"),
            }
        )

    usage = {
        "tokens_used": int(report.get("tokens_used") or 0),
        # WB-13：预算上限与是否耗尽一并给出，父可核对「子预算 ≤ 父剩余」与中止原因。
        "token_budget": (
            int(report.get("token_budget"))
            if report.get("token_budget") is not None
            else (int(token_budget) if token_budget is not None else None)
        ),
        "budget_exceeded": budget_exceeded,
        "duration_ms": duration_ms,
        "is_estimated": True,
    }
    error: Optional[dict[str, Any]] = None
    open_issues: list[Any] = []
    if status != "done":
        message = error_text or str(report.get("summary") or "") or status
        error = {
            "code": "budget_exceeded" if budget_exceeded else status,
            "message_chars": len(message),
            "message_sha256": hashlib.sha256(message.encode("utf-8")).hexdigest(),
            "retryable": False,
        }
        open_issues = [f"child run {status}"]
        for issue in report.get("open_issues") or []:
            open_issues.append(issue)

    result: dict[str, Any] = {
        "agent_run_id": agent_run_id,
        "task_id": task_id,
        "parent_task_id": parent_task_id,
        "agent_id": agent_id,
        "status": status,
        "summary": summary,
        "artifacts": artifacts,
        "diff": {"available": False, "reason": "wb8_no_worktree"},
        "checkpoint_refs": [{"unavailable": True, "reason": "wb8_ephemeral_checkpointer"}],
        "conflicts": [],
        "usage": usage,
        "error": error,
        "open_issues": open_issues,
        "evidence": evidence,
        # WB-10 / D7：审计用有效工具与生效模式（引用/枚举，不含命令原文）
        "effective_tools": effective_tools,
        "permission_mode": effective_mode,
        # WB-11 / D6：隔离与写作用域引用（shared 时与此前结果兼容，diff 仍是同一形状）
        "isolation": isolation_mode,
    }
    if scope is not None:
        result["write_scope"] = (
            {"ignored": True, "reason": "read_only"}
            if scope_ignored_readonly
            else scope.to_dict()
        )
    if worktree_info is not None and worktree_manager is not None:
        # 保留 worktree 供评审；结果只放引用（路径/分支/base/补丁哈希），不自动合并。
        result["worktree"] = worktree_info.to_dict()
        result["diff"] = worktree_manager.diff(
            worktree_info.path, base_ref=worktree_info.base_ref or base_ref
        )
        if status == "done":
            result["open_issues"].append("worktree_pending_review（未自动合并）")
    if role:
        result["role"] = role
    return result


async def _finalize_delegate_terminal(
    *,
    task_id: int,
    run_id: str,
    status: str,
    message: str,
) -> None:
    """子 run 的失败/取消收口（best-effort）：回调 Java 置终态，避免遗留 pending run。

    正常完成路径由 ``_persist_subtask_status`` 回调（run_supervisor_task 内），本函数只处理
    异常/取消这类“没走到收尾回调”的路径；回调失败只记日志，不覆盖原始异常。
    """
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            task_id,
            status=status if status in ("error", "cancelled") else "error",
            result_summary=message[:200] or None,
            error_message=(message[:500] if status == "error" else None),
            run_id=run_id,
        )
    except Exception as exc:  # noqa: BLE001 - 收口回调失败不改变原始异常
        logger.warning(
            "delegate 子 run 收口回调失败：task_id=%s run_id=%s status=%s error=%s",
            task_id, run_id, status, type(exc).__name__,
        )


async def _run_single(
    runner: WorkerRunner,
    subtask: Subtask,
    agent_config: Optional[_o().AgentConfig],
) -> dict[str, Any]:
    """执行单个子任务；缺配置时直接失败（避免用错 Agent）。"""
    if agent_config is None:
        raise _o().ApiError(
            _o().ErrorCode.PARAM_INVALID,
            f"子任务 {subtask.task_id} 未提供 Agent 配置（agent_id={subtask.agent_id}）",
            http_status=400,
        )
    return await runner(subtask, agent_config)


async def _report_parent_status(
    parent_task_id: int,
    status: str,
    aggregation: dict[str, Any],
    run_id: Optional[str] = None,
) -> None:
    """回调 Java 更新**父任务**状态 + 汇总摘要（best-effort）。

    ``run_id`` 为父任务在 Java ``task_runs`` 的 run（P5/D4）；旧请求为空时维持旧行为。
    """
    try:
        from app.services.java_callback import get_java_callback_client

        client = get_java_callback_client()
        await client.report_task_status(
            parent_task_id,
            status=_CONTRACT_TASK_STATUS.get(status, status),
            result_summary=(aggregation.get("summary") or "")[:200] or None,
            run_id=run_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("父任务状态回调失败：task_id=%s error=%s", parent_task_id, type(exc).__name__)


def register_team_supervisor(
    *,
    parent_task_id: int,
    user_id: int,
    child_task_ids: Sequence[int],
    session_id: str = "",
    workspace_path: str = "",
    run_id: Optional[str] = None,
) -> _o().TaskRunContext:
    """把团队父任务登记为 supervisor 运行态（WB-15 / R-10P）。

    目的：父任务 ``stop`` 走既有 ``_stop_supervisor_task`` 级联——按
    ``child_task_ids`` 取消成员图协程句柄（成员 run 由各自图取消回调收口），
    团队 runner 只观察 ``ctx.cancelled`` 退出。

    R-10P：同时启动父任务 run 心跳（``_start_run_heartbeat_for``，幂等），
    与旧 supervisor 口径一致（30s 心跳，Java 按 run 心跳判失联）。

    幂等/不双停：重复登记复用已登记的 ctx 与心跳；若父任务已被旧 supervisor
    登记（supervisor ctx 非本函数创建），直接复用其 ctx，**不覆盖也不重复启动**，
    注销时也不会停别人的心跳。
    """
    existing = _o()._running_tasks.get(parent_task_id)
    owned = _o()._team_supervisor_contexts.get(parent_task_id)
    if owned is not None and existing is None:
        # 已被 stop 收尾（ctx 已释放）：不复活父任务/心跳。
        return owned
    if existing is not None and owned is not existing:
        if not existing.is_supervisor:
            raise _o().ApiError(
                _o().ErrorCode.PARAM_INVALID,
                f"parent_busy：任务 {parent_task_id} 正在运行，不能登记为团队父任务",
                http_status=400,
            )
        # 旧 supervisor 已登记：复用（不重复启动心跳、不覆盖 ctx，注销时非本 runner 所有）。
        existing.child_task_ids.update(int(task_id) for task_id in child_task_ids)
        for task_id in child_task_ids:
            _o()._task_parent_links[int(task_id)] = parent_task_id
        if session_id and not existing.session_id:
            existing.session_id = session_id
        if workspace_path and not existing.workspace_path:
            existing.workspace_path = workspace_path
        if run_id and not existing.run_id:
            existing.run_id = run_id
        _o()._start_run_heartbeat_for(parent_task_id, existing.run_id or run_id)
        return existing

    if existing is not None:
        # 本 runner 之前登记过：复用 ctx，仅更新成员集合（重复调用幂等）。
        existing.child_task_ids.update(int(task_id) for task_id in child_task_ids)
        for task_id in child_task_ids:
            _o()._task_parent_links[int(task_id)] = parent_task_id
        _o()._start_run_heartbeat_for(parent_task_id, existing.run_id or run_id)
        return existing

    ctx = _o().TaskRunContext(
        task_id=parent_task_id,
        agent_id=0,
        user_id=user_id,
        command_mode="goal",
        workspace_path=workspace_path,
        input_text="",
        agent_config=_o().AgentConfig(id=0, name="团队协调者"),
        session_id=session_id,
        run_id=run_id or "",
        is_supervisor=True,
    )
    ctx.child_task_ids.update(int(task_id) for task_id in child_task_ids)
    _o()._running_tasks[parent_task_id] = ctx
    _o()._team_supervisor_contexts[parent_task_id] = ctx
    for task_id in child_task_ids:
        _o()._task_parent_links[int(task_id)] = parent_task_id
    # R-10P：父 run 心跳覆盖整段团队编排（成员+汇总可能远超 Java 失联阈值）。
    _o()._start_run_heartbeat_for(parent_task_id, ctx.run_id)
    return ctx


def unregister_team_supervisor(parent_task_id: int) -> None:
    """清理团队父任务运行态（幂等；不动成员句柄，由各自图结束时清理）。

    R-10P：只注销**本 runner 登记**的 ctx 与心跳；若父任务由旧 supervisor 登记
    （或已由别处清理），本函数是 no-op —— 不覆盖、不双停。
    """
    ctx = _o()._team_supervisor_contexts.pop(parent_task_id, None)
    if ctx is None:
        return
    for task_id in list(ctx.child_task_ids):
        if _o()._task_parent_links.get(task_id) == parent_task_id:
            _o()._task_parent_links.pop(task_id, None)
    if _o()._running_tasks.get(parent_task_id) is not ctx:
        # 已被旧 supervisor 接管或已被 stop 收尾：不碰别人的句柄/心跳（不双停）。
        return
    _o()._running_tasks.pop(parent_task_id, None)
    try:
        asyncio.get_running_loop().create_task(_o()._release_task_claim(parent_task_id))
    except RuntimeError:
        pass
    _o()._task_handles.pop(parent_task_id, None)
    _o()._revoked_mandates.pop(parent_task_id, None)
    _o()._stop_run_heartbeat(parent_task_id)

