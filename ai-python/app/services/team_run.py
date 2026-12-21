"""WB-15 Stage C1 · 团队执行 runner（调度 WB-14 已创建的成员 run，不新建任何实体）。

执行模型（2026-11-23 用户拍板）
------------------------------
WB-14 确认后，成员子任务 / run / mandate 已由 Java 在同一事务里建好；本模块**只调度并
触发这些既有 run**：

1. 复用 ``app.core.orchestrator.TaskScheduler``（纯规则）做依赖拓扑、并发 ≤4、同 Agent
   并发 ≤1、单成员 600s、父 1800s——不复制调度器、不新增持久队列；
2. 每个就绪成员经 **Java 内部端点** ``POST /api/v1/internal/tasks/{task_id}/runs/{run_id}/execute``
   触发其既有 run（Java 用既有 run 调 Python ``/api/v1/tasks/execute``，不另建 run/task/mandate）；
   同一端点是**幂等**的：running 返回 running、ended 返回终态，因此 runner 重复调用同一端点
   即完成「等待终态」；
3. 成员终态后读子任务结果（run/tasks 行由 Java 权威投影），父任务保留汇总：走既有
   ``PUT /api/v1/callback/tasks/{task_id}/status``（写 ``tasks.result_summary``）与
   ``POST /api/v1/callback/reports``（写 ``work_reports``）路径，不新增状态/事件/表；
4. 失败语义（C-D9）：成员失败（非 critical）→ 父 ``done`` + 结果摘要/工作简报 ``partial``，
   下游依赖标记 blocked（不再触发，run 由既有状态回调收口）；``critical=true`` 成员失败 →
   父 ``error``；**不伪造 done**（失败成员保持 error，汇总列缺失项/证据）；不自动重试；
5. 取消：父 stop 由既有 ``orchestrator.stop_task`` 级联取消成员图句柄（团队父任务登记为
   supervisor ctx），runner 观察 ``ctx.cancelled`` 后只做收尾，不重复取消。

未覆盖 / 已知限制（报告冻结）
-----------------------------
- 计划里的 ``isolation=worktree`` 在本执行通道（``/tasks/execute`` 主图）没有承载字段，
  C1 团队通道**只支持 shared**；worktree 成员在 Java 确认/启动与 Python 启动时均**明确拒绝**
  （``team_isolation_unsupported``），避免静默降级为共享工作区。
- ``write_scope`` 仍只留痕于计划快照（无执行承载字段）；``permission_mode`` 已贯通：
  成员 execute 请求体带 ``{permission_mode, approval_task_id=父任务}``，Python 策略层
  取 ``min(父全局, 成员模式)``，审批面板/回执归父任务。
  工具收窄与预算已由 WB-14 落在成员 mandate / ``tasks.token_budget`` 上，执行仍生效。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, Sequence

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

#: 单父任务成员上限（与 WB-14 / SchedulerLimits 一致）
MAX_MEMBERS = 4
#: 父任务总执行预算（秒）；超时即停止剩余成员并以 error 收口（与 C-D5 一致）
PARENT_TIMEOUT_SECONDS = 1800.0
#: 轮询 Java 幂等执行端点的间隔（秒）
DEFAULT_POLL_INTERVAL = 2.0

#: 任务终态（与 orchestrator.TERMINAL_TASK_STATES 同值；避免模块级循环导入）
_TERMINAL_TASK_STATUSES = frozenset({"done", "error", "cancelled", "timeout"})
#: 失败态（critical 判定用）
_FAILED_STATUSES = frozenset({"error", "timeout", "cancelled"})


# ---------------------------------------------------------------------------
# 数据结构与请求解析
# ---------------------------------------------------------------------------


@dataclass
class TeamRunMember:
    """一个既有成员子任务 / run（不再创建任何实体）。"""

    task_id: int
    run_id: str
    agent_id: int
    key: str = ""
    role: str = ""
    description: str = ""
    depends_on: tuple[int, ...] = ()
    budget: Optional[int] = None
    critical: bool = False
    isolation: str = "shared"
    permission_mode: Optional[str] = None


@dataclass
class TeamRunOutcome:
    """父汇总结果（写 result_summary / work_report 用）。"""

    parent_task_id: int
    status: str
    summary: str
    partial: bool
    members: list[dict[str, Any]] = field(default_factory=list)
    blocked: list[int] = field(default_factory=list)
    open_issues: list[dict[str, Any]] = field(default_factory=list)


def _bad_request(message: str, reason: str = "invalid_request") -> ApiError:
    return ApiError(ErrorCode.PARAM_INVALID, f"{reason}：{message}", http_status=400)


def _ensure_enabled() -> None:
    if not bool(getattr(settings, "ag_team_enabled", False)):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "team_disabled：团队功能未开启（ag_team_enabled=false）",
            http_status=400,
        )


def parse_team_run_request(payload: Any) -> tuple[int, int, list[TeamRunMember]]:
    """校验内部 ``/team-run`` 请求并返回 ``(parent_task_id, user_id, members)``。

    校验（fail-closed，不静默改计划）：成员 1..4、key/task_id/run_id 唯一、
    ``depends_on`` 引用已存在成员、无自依赖、无环、``run_id`` 非空、
    ``isolation`` 仅 ``shared``（worktree 通道本卡不支持，明确拒绝）。
    """
    task_id = int(getattr(payload, "parent_task_id", 0) or 0)
    if task_id <= 0:
        raise _bad_request("parent_task_id 必须为正整数")
    user_id = int(getattr(payload, "user_id", 0) or 0)
    if user_id <= 0:
        raise _bad_request("user_id 必须为正整数")
    raw_members = list(getattr(payload, "members", None) or [])
    if not raw_members:
        raise _bad_request("members 不能为空", "members_empty")
    if len(raw_members) > MAX_MEMBERS:
        raise _bad_request(
            f"团队执行并发上限为 {MAX_MEMBERS} 个成员", "members_limit"
        )

    members: list[TeamRunMember] = []
    seen_task_ids: set[int] = set()
    seen_run_ids: set[str] = set()
    seen_keys: set[str] = set()
    for index, item in enumerate(raw_members):
        member_task_id = int(getattr(item, "task_id", 0) or 0)
        if member_task_id <= 0:
            raise _bad_request(f"members[{index}].task_id 必须为正整数")
        if member_task_id in seen_task_ids:
            raise _bad_request(f"members[{index}].task_id 重复：{member_task_id}")
        seen_task_ids.add(member_task_id)
        run_id = str(getattr(item, "run_id", "") or "").strip()
        if not run_id:
            raise _bad_request(f"members[{index}].run_id 不能为空")
        if run_id in seen_run_ids:
            raise _bad_request(f"members[{index}].run_id 重复")
        seen_run_ids.add(run_id)
        agent_id = int(getattr(item, "agent_id", 0) or 0)
        if agent_id <= 0:
            raise _bad_request(f"members[{index}].agent_id 必须为正整数")
        key = str(getattr(item, "key", "") or "").strip()
        if key:
            if key in seen_keys:
                raise _bad_request(f"members[{index}].key 重复：{key}")
            seen_keys.add(key)
        isolation = str(getattr(item, "isolation", "shared") or "shared").strip().lower()
        if isolation not in ("shared", "worktree"):
            raise _bad_request(f"members[{index}].isolation 非法")
        if isolation == "worktree":
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "team_isolation_unsupported：团队执行暂不支持 worktree 隔离成员"
                "（既有 run 经 /tasks/execute 通道执行，无 worktree 承载字段）",
                http_status=400,
            )
        budget = getattr(item, "budget", None)
        if budget is not None:
            try:
                budget = int(budget)
            except (TypeError, ValueError):
                raise _bad_request(f"members[{index}].budget 必须为正整数")
            if budget <= 0:
                raise _bad_request(f"members[{index}].budget 必须为正整数")
        members.append(
            TeamRunMember(
                task_id=member_task_id,
                run_id=run_id,
                agent_id=agent_id,
                key=key,
                role=str(getattr(item, "role", "") or ""),
                description=str(getattr(item, "description", "") or ""),
                depends_on=tuple(int(dep) for dep in (getattr(item, "depends_on", None) or [])),
                budget=budget,
                critical=bool(getattr(item, "critical", False)),
                isolation=isolation,
                permission_mode=getattr(item, "permission_mode", None),
            )
        )

    known = {member.task_id for member in members}
    for member in members:
        if member.task_id in member.depends_on:
            raise _bad_request(f"成员 {member.task_id} 不能依赖自身", "cycle")
        for dep in member.depends_on:
            if dep not in known:
                raise _bad_request(
                    f"成员 {member.task_id} 依赖了不存在的成员 {dep}", "unknown_dependency"
                )
    _assert_acyclic(members)
    return task_id, user_id, members


def _assert_acyclic(members: Sequence[TeamRunMember]) -> None:
    """Kahn 拓扑校验：环 → ``cycle``。"""
    indegree = {member.task_id: len(set(member.depends_on)) for member in members}
    outgoing: dict[int, list[int]] = {member.task_id: [] for member in members}
    for member in members:
        for dep in set(member.depends_on):
            outgoing[dep].append(member.task_id)
    ready = [task_id for task_id, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        current = ready.pop()
        visited += 1
        for child in outgoing[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited != len(members):
        raise _bad_request("成员依赖存在环", "cycle")


# ---------------------------------------------------------------------------
# Java 内部端点客户端：触发/轮询既有 run（幂等）
# ---------------------------------------------------------------------------


class TeamRunJavaClient:
    """调用 Java ``POST /api/v1/internal/tasks/{task_id}/runs/{run_id}/execute``。

    同一端点既是「触发」也是「等待」：running 返回 running、ended 返回终态，
    runner 只要重复调用即可（幂等，不重复建实体）。
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        *,
        timeout: float = 10.0,
        client: Any = None,
    ) -> None:
        self._base_url = (base_url or settings.java_api_base_url).rstrip("/")
        self._timeout = timeout
        self._client = client

    def _ensure_client(self) -> Any:
        if self._client is None:
            try:
                # R-04：Java 内部端点走内部工厂（trust_env=False），
                # 不读取宿主 HTTP(S)_PROXY/NO_PROXY，避免异常 NO_PROXY 使构造直接失败。
                from app.core.http import internal_async_client
            except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500
                ) from exc
            self._client = internal_async_client(
                base_url=self._base_url, timeout=self._timeout
            )
        return self._client

    def _headers(self) -> dict[str, str]:
        return {
            "X-Internal-Key": settings.require_internal_task_key(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def execute_run(
        self,
        task_id: int,
        run_id: str,
        *,
        permission_mode: Optional[str] = None,
        approval_task_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """触发/查询既有 run；返回 Java ``data`` 或抛 ``ApiError``（4xx 视为终态失败）。

        WB-15 C1：请求体下发成员 ``permission_mode`` 与 ``approval_task_id``（父任务），
        由 Java 原样写入 Python ``/tasks/execute``；审批面板/回执归父任务。
        """
        client = self._ensure_client()
        response = await client.post(
            f"/api/v1/internal/tasks/{task_id}/runs/{run_id}/execute",
            headers=self._headers(),
            json={
                "permission_mode": permission_mode,
                "approval_task_id": approval_task_id,
            },
        )
        status = int(getattr(response, "status_code", 200))
        if status >= 500 or status in (408, 429):
            raise ApiError(
                ErrorCode.INTERNAL_ERROR, "内部执行端点暂不可用", http_status=502
            )
        try:
            body = response.json()
        except Exception as exc:  # noqa: BLE001 - 响应非法按协议错误处理
            raise ApiError(
                ErrorCode.INTERNAL_ERROR, "内部执行端点响应非法", http_status=502
            ) from exc
        data = body.get("data") if isinstance(body, dict) else None
        if status >= 400:
            reason = "execute_rejected"
            message = body.get("message") if isinstance(body, dict) else ""
            if isinstance(data, dict):
                reason = str(data.get("reason_code") or reason)
            raise ApiError(
                ErrorCode.PARAM_INVALID, f"{reason}：{message}"[:300], http_status=400
            )
        if not isinstance(data, dict):
            raise ApiError(
                ErrorCode.INTERNAL_ERROR, "内部执行端点缺少 data 对象", http_status=502
            )
        return data


# ---------------------------------------------------------------------------
# 父/成员回调（复用既有 callback 路径）
# ---------------------------------------------------------------------------


async def _default_report_parent(
    parent_task_id: int,
    *,
    status: str,
    result_summary: Optional[str],
    run_id: Optional[str] = None,
) -> None:
    from app.services.java_callback import get_java_callback_client

    await get_java_callback_client().report_task_status(
        parent_task_id, status=status, result_summary=result_summary, run_id=run_id
    )


async def _default_report_member(
    member: TeamRunMember,
    *,
    status: str,
    result_summary: Optional[str],
    error_message: Optional[str] = None,
) -> None:
    from app.services.java_callback import get_java_callback_client

    await get_java_callback_client().report_task_status(
        member.task_id,
        status=status,
        result_summary=result_summary,
        error_message=error_message,
        run_id=member.run_id,
    )


async def _default_report_work_report(
    *,
    parent_task_id: int,
    parent_agent_id: int,
    status: str,
    summary: str,
    members: Sequence[dict[str, Any]],
    open_issues: Sequence[dict[str, Any]],
) -> None:
    from app.schemas.callback import CallbackReportRequest
    from app.services.java_callback import get_java_callback_client

    payload = CallbackReportRequest(
        request_id=f"team-report-{parent_task_id}",
        agent_id=parent_agent_id or 0,
        task_id=parent_task_id,
        status=status,
        summary=summary[:2000],
        deliverables=[],
        conclusions=[
            {
                "claim": f"成员 {item['task_id']}（{item.get('role') or item.get('key') or '-'}）"
                f"执行状态：{item['status']}",
                "sources": [item["task_id"]],
            }
            for item in members
        ],
        evidence=[
            {
                "source": "team_member",
                "task_id": item["task_id"],
                "agent_id": item.get("agent_id"),
                "run_id": item.get("run_id"),
                "status": item["status"],
                "critical": bool(item.get("critical")),
            }
            for item in members
        ],
        open_issues=list(open_issues),
    )
    await get_java_callback_client().report_work_report(payload)


async def _default_cancel_member(member: TeamRunMember) -> None:
    """父 stop 的级联由既有 supervisor ctx 完成；这里只兜底未登记句柄的成员 run。"""
    from app.core import orchestrator

    try:
        await orchestrator.stop_task(member.task_id)
    except ApiError as exc:
        if exc.http_status != 404:
            raise
        # 未在运行（尚未触发/已结束）：由下方状态回调收口 run，避免 dangling pending。


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def _member_payload(member: TeamRunMember, *, status: str, summary: Optional[str]) -> dict[str, Any]:
    return {
        "task_id": member.task_id,
        "run_id": member.run_id,
        "agent_id": member.agent_id,
        "key": member.key,
        "role": member.role,
        "status": status,
        "critical": member.critical,
        "depends_on": list(member.depends_on),
        "summary": summary or "",
    }


async def run_team_task(
    *,
    parent_task_id: int,
    parent_agent_id: int = 0,
    user_id: int,
    members: Sequence[TeamRunMember],
    session_id: str = "",
    workspace_path: str = "",
    parent_run_id: Optional[str] = None,
    limits: Any = None,
    probe: Optional[Callable[[TeamRunMember], Awaitable[dict[str, Any]]]] = None,
    cancel_member: Optional[Callable[[TeamRunMember], Awaitable[None]]] = None,
    report_member: Optional[Callable[..., Awaitable[None]]] = None,
    report_parent: Optional[Callable[..., Awaitable[None]]] = None,
    report_work_report: Optional[Callable[..., Awaitable[None]]] = None,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    time_source: Optional[Callable[[], float]] = None,
) -> dict[str, Any]:
    """调度并等待既有成员 run，最后写父汇总（详见模块文档）。"""
    from app.core.orchestrator import (
        SchedulerLimits,
        Subtask,
        TaskScheduler,
        register_team_supervisor,
        unregister_team_supervisor,
    )

    scheduler = TaskScheduler(
        limits=limits or SchedulerLimits(), time_source=time_source or time.monotonic
    )
    member_by_id = {member.task_id: member for member in members}
    for member in members:
        scheduler.add(
            Subtask(
                task_id=member.task_id,
                agent_id=member.agent_id,
                description=member.description or member.role or f"团队成员 {member.key}",
                parent_task_id=parent_task_id,
                run_id=member.run_id,
                depends_on=tuple(member.depends_on),
            )
        )

    ctx = register_team_supervisor(
        parent_task_id=parent_task_id,
        user_id=user_id,
        child_task_ids=[member.task_id for member in members],
        session_id=session_id,
        workspace_path=workspace_path,
        run_id=parent_run_id,
    )

    java_client: Optional[TeamRunJavaClient] = None

    async def _probe(member: TeamRunMember) -> dict[str, Any]:
        nonlocal java_client
        if probe is not None:
            return await probe(member)
        if java_client is None:
            java_client = TeamRunJavaClient()
        # WB-15 C1：成员权限模式原样下发；审批归父任务（成员任务 id 只用于审计）。
        return await java_client.execute_run(
            member.task_id,
            member.run_id,
            permission_mode=member.permission_mode,
            approval_task_id=parent_task_id,
        )

    async def _cancel(member: TeamRunMember) -> None:
        if cancel_member is not None:
            await cancel_member(member)
            return
        await _default_cancel_member(member)

    async def _report_member(member: TeamRunMember, *, status: str, summary: Optional[str],
                             error_message: Optional[str] = None) -> None:
        try:
            if report_member is not None:
                await report_member(member, status=status, result_summary=summary,
                                    error_message=error_message)
            else:
                await _default_report_member(member, status=status, result_summary=summary,
                                             error_message=error_message)
        except Exception as exc:  # noqa: BLE001 - 收尾回调 best-effort
            logger.debug("团队成员状态回调失败：task_id=%s %s", member.task_id, type(exc).__name__)

    async def _stop_member(member: TeamRunMember) -> None:
        try:
            await _cancel(member)
        except Exception as exc:  # noqa: BLE001 - 停止 best-effort
            logger.debug("团队成员停止失败：task_id=%s %s", member.task_id, type(exc).__name__)

    started_at = (time_source or time.monotonic)()
    reports: dict[int, dict[str, Any]] = {}
    cancelled_by_parent = False

    async def _wait_member(st: Subtask) -> dict[str, Any]:
        member = member_by_id[st.task_id]
        while True:
            if ctx.cancelled:
                return {"status": "cancelled", "summary": "团队已停止"}
            remaining = scheduler.remaining_seconds(st.task_id)
            if remaining is not None and remaining <= 0:
                scheduler.mark_timeout(st.task_id)
                await _stop_member(member)
                return {"status": "timeout", "summary": "成员执行超时（600s）"}
            try:
                data = await _probe(member)
            except ApiError as exc:
                # 4xx（run 不存在/被拒）按成员失败收口；5xx 在剩余预算内继续轮询
                if exc.http_status == 400:
                    return {"status": "error", "summary": exc.message[:200]}
                data = None
            except Exception as exc:  # noqa: BLE001 - 瞬时传输错误按可重试处理
                logger.debug("成员执行端点暂不可用：task_id=%s %s",
                             member.task_id, type(exc).__name__)
                data = None
            if isinstance(data, dict):
                task_status = str(data.get("task_status") or "").strip().lower()
                run_state = str(data.get("run_state") or "").strip().lower()
                if run_state == "ended" or task_status in _TERMINAL_TASK_STATUSES:
                    status = task_status if task_status in _TERMINAL_TASK_STATUSES else "error"
                    return {
                        "status": status,
                        "summary": data.get("result_summary") or data.get("error_message") or "",
                    }
            await sleep(poll_interval)

    try:
        while not scheduler.is_finished():
            if ctx.cancelled:
                cancelled_by_parent = True
                # 既有 supervisor 级联已取消成员图句柄；这里只补「未登记句柄/尚未触发」
                # 成员的状态收口（幂等：已终态的重复回调会被 Java 拒绝），不重复取消。
                for st in scheduler.all():
                    if st.is_terminal():
                        continue
                    scheduler.mark_cancelled(st.task_id)
                    await _report_member(
                        member_by_id[st.task_id],
                        status="cancelled",
                        summary="团队已停止，成员随父任务取消",
                    )
                    reports[st.task_id] = _member_payload(
                        member_by_id[st.task_id],
                        status="cancelled",
                        summary="团队已停止，成员随父任务取消",
                    )
                break
            if (time_source or time.monotonic)() - started_at > PARENT_TIMEOUT_SECONDS:
                logger.warning("团队执行超过父总预算：parent_task_id=%s", parent_task_id)
                for st in scheduler.all():
                    if not st.is_terminal():
                        scheduler.mark_timeout(st.task_id)
                        await _stop_member(member_by_id[st.task_id])
                break

            # ① 超时巡检（纯规则，先于任何调度决定）
            for timed_out_id in scheduler.tick():
                st = scheduler.get(timed_out_id)
                if st is None:
                    continue
                await _stop_member(member_by_id[st.task_id])
                await _report_member(
                    member_by_id[st.task_id], status="error", summary="成员执行超时"
                )

            batch = scheduler.next_batch()
            if not batch:
                break
            for st in batch:
                scheduler.mark_running(st.task_id)
                logger.info(
                    "团队调度成员开始：parent=%s task_id=%s run_id=%s agent_id=%s",
                    parent_task_id, st.task_id, st.run_id, st.agent_id,
                )
            results = await asyncio.gather(
                *[_wait_member(st) for st in batch], return_exceptions=True
            )
            for st, result in zip(batch, results):
                if isinstance(result, dict):
                    status = str(result.get("status") or "error")
                    summary = str(result.get("summary") or "")
                else:
                    status, summary = "error", type(result).__name__
                if status == "done":
                    scheduler.mark_done(st.task_id, result=summary)
                elif status == "cancelled":
                    scheduler.mark_cancelled(st.task_id)
                    # 成员因父取消返回 cancelled 时，既有级联只停了 Python 图；
                    # 必须显式回调 Java 收口子任务/run（否则会停在 executing/pending）。
                    await _report_member(
                        member_by_id[st.task_id],
                        status="cancelled",
                        summary="团队已停止，成员随父任务取消",
                    )
                elif status == "timeout":
                    scheduler.mark_timeout(st.task_id)
                else:
                    status = "error"
                    scheduler.mark_error(st.task_id, summary or "成员执行失败")
                reports[st.task_id] = _member_payload(
                    member_by_id[st.task_id], status=status, summary=summary
                )

        # ② 依赖传播后被阻塞的成员（未触发）：收口其既有 run，避免 dangling pending
        for st in scheduler.all():
            if cancelled_by_parent:
                break
            if st.is_terminal() and st.attempts == 0:
                member = member_by_id[st.task_id]
                await _report_member(
                    member,
                    status="cancelled" if cancelled_by_parent else "error",
                    summary="上游依赖失败，任务被阻塞（blocked）",
                    error_message=None if cancelled_by_parent else "blocked：上游依赖失败",
                )
                reports.setdefault(
                    st.task_id,
                    _member_payload(
                        member,
                        status="cancelled" if cancelled_by_parent else "error",
                        summary="上游依赖失败，任务被阻塞（blocked）",
                    ),
                )

        outcome = _summarize(
            parent_task_id=parent_task_id,
            members=members,
            scheduler=scheduler,
            reports=reports,
            cancelled=cancelled_by_parent or bool(ctx.cancelled),
        )
    except BaseException:
        # 主流程异常：汇总/上报不会执行，这里必须注销 ctx 与心跳，避免心跳空转泄漏
        # （否则父任务永远「存活」，run 看门狗也不再收口）。
        unregister_team_supervisor(parent_task_id)
        raise
    finally:
        if java_client is not None:
            client = getattr(java_client, "_client", None)
            if client is not None and hasattr(client, "aclose"):
                try:
                    await client.aclose()
                except Exception:  # noqa: BLE001
                    pass

    # ③ 父汇总（既有 callback/report 路径；best-effort，不伪造 done）
    #
    # R-10J：父任务 run 心跳必须覆盖汇总与上报阶段——成员全部终态后 Java 的
    # 「未终态子任务」豁免失效，若此刻停心跳，父任务会被 run 看门狗按
    # task_runs.heartbeat_at 判失联（90s）并收口为 error。故 unregister（停心跳）
    # 放到父状态回调之后：回调成功会把父 run 收口为 ended，心跳随后停止。
    try:
        try:
            if report_parent is not None:
                await report_parent(
                    parent_task_id,
                    status=outcome.status,
                    result_summary=outcome.summary[:200],
                    run_id=parent_run_id,
                )
            else:
                await _default_report_parent(
                    parent_task_id,
                    status=outcome.status,
                    result_summary=outcome.summary[:200],
                    run_id=parent_run_id,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "团队父任务状态回调失败：parent=%s %s", parent_task_id, type(exc).__name__
            )

        try:
            # V-4 假完成回归：取消不是完成——父任务已 cancelled 时汇总不得写成 done；
            # 失败（critical）写 failed，其余未完成（含成员失败/超时/阻塞）写 partial。
            if outcome.status == "error":
                report_status = "failed"
            elif outcome.status == "cancelled" or outcome.partial:
                report_status = "partial"
            else:
                report_status = "done"
            kwargs = dict(
                parent_task_id=parent_task_id,
                parent_agent_id=parent_agent_id,
                status=report_status,
                summary=outcome.summary,
                members=outcome.members,
                open_issues=outcome.open_issues,
            )
            if report_work_report is not None:
                await report_work_report(**kwargs)
            else:
                await _default_report_work_report(**kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "团队父任务报告回调失败：parent=%s %s", parent_task_id, type(exc).__name__
            )
    finally:
        # 汇总/上报结束才停心跳；异常路径也保证注销，避免 ctx/心跳泄漏。
        unregister_team_supervisor(parent_task_id)

    return {
        "parent_task_id": parent_task_id,
        "status": outcome.status,
        "partial": outcome.partial,
        "summary": outcome.summary,
        "members": outcome.members,
        "blocked": outcome.blocked,
        "open_issues": outcome.open_issues,
    }


def _summarize(
    *,
    parent_task_id: int,
    members: Sequence[TeamRunMember],
    scheduler: Any,
    reports: dict[int, dict[str, Any]],
    cancelled: bool,
) -> TeamRunOutcome:
    """确定性汇总（不额外调 LLM）：列成员状态/失败原因/阻塞项，保留来源。"""
    member_reports: list[dict[str, Any]] = []
    failed_members: list[int] = []
    blocked: list[int] = []
    open_issues: list[dict[str, Any]] = []
    critical_failed = False
    for member in members:
        st = scheduler.get(member.task_id)
        status = st.status if st is not None else "error"
        report = reports.get(
            member.task_id,
            _member_payload(member, status=status, summary=(st.error if st else "") or ""),
        )
        report["status"] = status
        member_reports.append(report)
        if status in _FAILED_STATUSES:
            failed_members.append(member.task_id)
            issue = {
                "task_id": member.task_id,
                "status": status,
                "critical": member.critical,
                "reason": (st.error if st is not None else "") or status,
            }
            open_issues.append(issue)
            if status == "error" and st is not None and st.attempts == 0:
                blocked.append(member.task_id)
            if member.critical:
                critical_failed = True

    success = [item for item in member_reports if item["status"] == "done"]
    total = len(member_reports)
    if cancelled:
        status = "cancelled"
    elif critical_failed:
        status = "error"
    else:
        status = "done"
    partial = bool(failed_members) and status != "error"
    if status == "cancelled":
        summary = f"团队执行已停止：{len(success)}/{total} 成员完成"
    elif critical_failed:
        summary = (
            f"团队执行失败（critical 成员失败）：{len(success)}/{total} 成员完成；"
            f"失败/阻塞成员 {sorted(failed_members)}"
        )
    elif failed_members:
        summary = (
            f"partial｜团队执行部分完成：{len(success)}/{total} 成员完成；"
            f"失败/阻塞成员 {sorted(failed_members)}（非 critical，未伪造完成）"
        )
    else:
        summary = f"团队执行完成：{len(success)}/{total} 成员全部完成"
    return TeamRunOutcome(
        parent_task_id=parent_task_id,
        status=status,
        summary=summary,
        partial=partial,
        members=member_reports,
        blocked=blocked,
        open_issues=open_issues,
    )


# ---------------------------------------------------------------------------
# 进程内团队 run 注册（幂等：同一父任务不并发两个 runner）
# ---------------------------------------------------------------------------


_team_tasks: dict[int, asyncio.Task[Any]] = {}

#: 测试可替换的 runner 工厂（默认本模块 run_team_task）
_runner_factory: Callable[..., Awaitable[dict[str, Any]]] = run_team_task


def team_run_active(parent_task_id: int) -> bool:
    task = _team_tasks.get(parent_task_id)
    return task is not None and not task.done()


def _forget(parent_task_id: int, task: asyncio.Task[Any]) -> None:
    if _team_tasks.get(parent_task_id) is task:
        _team_tasks.pop(parent_task_id, None)


def start_team_run(payload: Any) -> dict[str, Any]:
    """校验并启动后台团队 runner；已运行则幂等返回当前成员列表（不重复启动）。"""
    _ensure_enabled()
    task_id, user_id, members = parse_team_run_request(payload)
    if int(getattr(payload, "parent_task_id", 0) or 0) != task_id:
        raise _bad_request("parent_task_id 不一致")
    member_view = [
        {
            "key": member.key,
            "role": member.role,
            "task_id": member.task_id,
            "run_id": member.run_id,
            "agent_id": member.agent_id,
            "depends_on": list(member.depends_on),
            "critical": member.critical,
        }
        for member in members
    ]
    if team_run_active(task_id):
        return {
            "parent_task_id": task_id,
            "status": "executing",
            "already_running": True,
            "members": member_view,
        }
    from app.core import orchestrator

    if orchestrator.get_run_context(task_id) is not None:
        raise _bad_request(
            "父任务自身仍在运行，不能启动团队执行", "parent_busy"
        )
    task = asyncio.create_task(
        _runner_factory(
            parent_task_id=task_id,
            parent_agent_id=int(getattr(payload, "parent_agent_id", 0) or 0),
            user_id=user_id,
            members=members,
            session_id=str(getattr(payload, "session_id", "") or ""),
            workspace_path=str(getattr(payload, "workspace_path", "") or ""),
            parent_run_id=getattr(payload, "run_id", None),
        )
    )
    _team_tasks[task_id] = task
    task.add_done_callback(lambda finished: _forget(task_id, finished))
    logger.info(
        "团队 runner 已启动：parent_task_id=%s members=%s", task_id, len(members)
    )
    return {
        "parent_task_id": task_id,
        "status": "executing",
        "already_running": False,
        "members": member_view,
    }


__all__ = [
    "DEFAULT_POLL_INTERVAL",
    "MAX_MEMBERS",
    "PARENT_TIMEOUT_SECONDS",
    "TeamRunJavaClient",
    "TeamRunMember",
    "TeamRunOutcome",
    "parse_team_run_request",
    "run_team_task",
    "start_team_run",
    "team_run_active",
]