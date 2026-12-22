"""Verbot Java -> Python 内部接口：任务/Agent/恢复/许可域（自 internal.py 拆分，2026-12-21）。"""

from __future__ import annotations

import hmac
import ipaddress
import logging
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.core import learning, orchestrator, recovery
from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, InternalResponse
from app.schemas.internal import (
    MEMORY_REINDEX_MAX_ITEMS,
    AgentStartRequest,
    CommMessageRequest,
    DayMindChangesRequest,
    DeadReplayRequest,
    DecomposeTaskRequest,
    LearningDecayRequest,
    MemoryReindexRequest,
    MemorySearchRequest,
    MandateRevokedRequest,
    McpTestRequest,
    RecoveryRehangRequest,
    SupervisorTaskRequest,
    TaskClarifyRequest,
    TaskExecuteRequest,
    TaskFeedbackRequest,
    TaskInputRequest,
    TaskModeRequest,
    TaskPermissionRequest,
    TaskPlanDecisionRequest,
    TaskSteerRequest,
    TeamPlanRequest,
    TeamRunRequest,
)

logger = logging.getLogger(__name__)

from app.routers.internal.common import logger, router, task_router  # noqa: F401


# ---------------------------------------------------------------------------
# 12.1 任务执行
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/execute",
    response_model=InternalResponse,
    summary="Java 下发任务到 Python 执行（文档 12.1）",
)
async def execute_task(payload: TaskExecuteRequest) -> InternalResponse:
    """接收任务并交由编排器执行。"""
    logger.info(
        "收到任务执行请求：task_id=%s agent_id=%s command_mode=%s",
        payload.task_id,
        payload.agent_id,
        payload.command_mode,
    )
    data = await orchestrator.submit_task(payload)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 12.2 停止任务
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/stop",
    response_model=InternalResponse,
    summary="停止指定任务（文档 12.2）",
)
async def stop_task(
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """停止指定任务。"""
    logger.info("收到停止任务请求：task_id=%s", task_id)
    data = await orchestrator.stop_task(task_id)
    return InternalResponse(data=data)


@task_router.post(
    "/tasks/{task_id}/pause",
    response_model=InternalResponse,
    summary="请求任务在安全边界暂停（AA-18）",
)
async def pause_task(
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """请求暂停；实际生效点在 ReAct turn 边界，由 Java 状态机等待 paused 回调。"""
    logger.info("收到暂停任务请求：task_id=%s", task_id)
    data = await orchestrator.request_pause_task(task_id)
    return InternalResponse(data=data)


@task_router.post(
    "/tasks/{task_id}/resume",
    response_model=InternalResponse,
    summary="从安全边界恢复任务（AA-18）",
)
async def resume_task(
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """从 pause_gate checkpoint 续跑（复用 mandate 复核与 run 心跳）。"""
    logger.info("收到恢复任务请求：task_id=%s", task_id)
    data = await orchestrator.request_resume_task(task_id)
    return InternalResponse(data=data)


@task_router.post(
    "/tasks/{task_id}/mandate/revoked",
    response_model=InternalResponse,
    summary="通知 Python 任务 Mandate 已撤销（V3-P）",
)
async def notify_task_mandate_revoked(
    task_id: Annotated[int, Path(description="任务 ID")],
    payload: Optional[MandateRevokedRequest] = None,
) -> InternalResponse:
    """Java 在撤销事务提交后推送（T0-3b：只通知 + 安全点重校验，不硬停）。

    仅对运行中的任务置撤销标记；任务未运行时为幂等 no-op，同样返回 200。
    """
    reason = payload.reason if payload is not None else None
    running = await orchestrator.notify_mandate_revoked_routed(task_id, reason)
    logger.info(
        "收到 Mandate 撤销通知：task_id=%s running=%s reason=%s", task_id, running, reason
    )
    return InternalResponse(data={"task_id": task_id, "notified": True})


# ---------------------------------------------------------------------------
# 12.3 启动 Agent
# ---------------------------------------------------------------------------


@task_router.post(
    "/agents/{agent_id}/start",
    response_model=InternalResponse,
    summary="启动 Agent（文档 12.3）",
)
async def start_agent(
    agent_id: Annotated[int, Path(description="Agent ID")],
    payload: Optional[AgentStartRequest] = None,
) -> InternalResponse:
    """启动 Agent。

    Java 在请求体内下发 ``user_id`` / ``agent_config`` / 解密后的 ``api_key``；
    M1-H 阻塞 C 修复：据 ``agent_config.workspace_id`` 填充 ``WorkspaceRegistry``，
    使跨工作区隔离在运行期生效（``payload`` 缺省时保持向后兼容）。
    """
    logger.info(
        "收到启动 Agent 请求：agent_id=%s workspace_id=%s",
        agent_id,
        payload.agent_config.workspace_id if payload is not None else None,
    )
    data = await orchestrator.start_agent(agent_id, payload)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 12.4 停止 Agent
# ---------------------------------------------------------------------------


@task_router.post(
    "/agents/{agent_id}/stop",
    response_model=InternalResponse,
    summary="停止 Agent（文档 12.4）",
)
async def stop_agent(
    agent_id: Annotated[int, Path(description="Agent ID")],
) -> InternalResponse:
    """停止 Agent。"""
    logger.info("收到停止 Agent 请求：agent_id=%s", agent_id)
    data = await orchestrator.stop_agent(agent_id)
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# Plan → Goal 运行中模式切换（2026-12-22 验收阻塞项：Plan 确认后切回执行）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/mode",
    response_model=InternalResponse,
    summary="运行中任务切换回执行模式（Plan → Goal）",
)
async def switch_task_mode(
    payload: TaskModeRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """写入运行期模式覆盖（Redis）；ReAct 循环下一轮生效并解除 Plan 只读门禁。"""
    from app.core import state as core_state

    try:
        await core_state.set_task_mode_override(int(task_id), payload.command_mode)
    except Exception as exc:  # noqa: BLE001 - Redis 不可用必须显式失败（Java 据此回滚 DB）
        logger.error(
            "写入任务模式覆盖失败：task_id=%s mode=%s error=%s",
            task_id,
            payload.command_mode,
            type(exc).__name__,
        )
        raise ApiError(
            ErrorCode.INTERNAL_ERROR, "模式切换暂不可用（运行态通道异常）", http_status=503
        ) from exc
    logger.info("任务模式切换已登记：task_id=%s command_mode=%s", task_id, payload.command_mode)
    return InternalResponse(
        data={"task_id": int(task_id), "command_mode": payload.command_mode}
    )


# ---------------------------------------------------------------------------
# 12.5 用户输入回复
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/input",
    response_model=InternalResponse,
    summary="转发用户回复给 Python（文档 12.5）",
)
async def submit_task_input(
    payload: TaskInputRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """把 waiting_input 状态下用户的回复转发给对应任务。"""
    logger.info(
        "收到用户输入回复：task_id=%s input_type=%s session_id=%s",
        task_id,
        payload.input_type,
        payload.session_id,
    )
    data = await orchestrator.submit_user_input(
        task_id=task_id,
        content=payload.content,
        input_type=payload.input_type,
        session_id=payload.session_id,
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# LA-11 / D1 显式「有用 / 没用」评价（Java 鉴权后转发）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/feedback",
    response_model=InternalResponse,
    summary="任务显式有用/没用评价（LA-11 / D1）",
)
async def submit_task_feedback(
    payload: TaskFeedbackRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """读取任务召回映射并应用 explicit_positive / explicit_negative（同任务幂等）。"""
    logger.info(
        "收到任务显式评价：task_id=%s user_id=%s agent_id=%s useful=%s",
        task_id,
        payload.user_id,
        payload.agent_id,
        payload.useful,
    )
    data = await learning.apply_explicit_feedback(
        task_id=int(task_id),
        user_id=int(payload.user_id),
        agent_id=int(payload.agent_id),
        useful=bool(payload.useful),
        run_id=str(payload.run_id or ""),
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# R-02 计划决策（approve / reject / edit / revise）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/plan-decision",
    response_model=InternalResponse,
    summary="转发计划决策给 Python（R-02）",
)
async def submit_task_plan_decision(
    payload: TaskPlanDecisionRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """计划决策：同一 ``task_id+expected_plan_hash+decision`` 10 分钟内幂等一次。

    Java 是任务状态真源（executing/cancelled 由其条件更新落库）；Python 只负责
    ``Command(resume=...)`` 恢复挂起图，**reject 不调用 stop_task**。
    """
    logger.info(
        "收到计划决策：task_id=%s decision=%s has_steps=%s has_hash=%s",
        task_id,
        payload.decision,
        bool(payload.plan_steps),
        bool(payload.expected_plan_hash),
    )
    data = await orchestrator.submit_plan_decision(
        task_id=task_id,
        decision=payload.decision,
        plan_steps=(
            [step.model_dump(exclude_none=True) for step in payload.plan_steps]
            if payload.plan_steps
            else None
        ),
        instruction=payload.instruction,
        expected_plan_hash=payload.expected_plan_hash,
        session_id=payload.session_id,
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# SE-6B / D58 澄清卡续跑（无新 WS 事件；走 conversation_message.metadata.clarify）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/clarify",
    response_model=InternalResponse,
    summary="转发澄清卡续跑给 Python（SE-6B / D58）",
)
async def submit_task_clarify(
    payload: TaskClarifyRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """澄清卡续跑：resumeToken 幂等（Redis SETNX），后台同 thread 续跑。"""
    from app.core import clarify
    from app.core.clarify import ClarifyDeps

    logger.info(
        "收到澄清卡续跑：task_id=%s skip=%s slot_patch=%s other=%s",
        task_id,
        payload.skip,
        bool(payload.slot_patch),
        bool(payload.other_text),
    )
    data = await clarify.resume_clarify(
        task_id=task_id,
        resume_token=payload.resume_token,
        session_id=payload.session_id,
        slot_patch=payload.slot_patch,
        other_text=payload.other_text,
        skip=payload.skip,
        # 方案 A（SE-6B §5.4）：复用 orchestrator 的 mandate 守卫 + run 心跳续跑
        deps=ClarifyDeps(schedule_resume=orchestrator.schedule_clarify_resume),
    )
    # 内部契约（python-internal.yaml#TaskClarifyData）是 snake_case；核心函数按历史
    # 口径返回 cardVersion/newIntents，这里统一转成契约键，避免 Java 反序列化丢字段。
    renames = {"cardVersion": "card_version", "newIntents": "new_intents"}
    wire = {
        renames.get(str(key), str(key)): value
        for key, value in dict(data or {}).items()
    }
    return InternalResponse(data=wire)


# ---------------------------------------------------------------------------
# P2-02 DayMind ChangeLog/Webhook（默认关闭；按 event_id 去重后入 Autonomy Inbox）
# ---------------------------------------------------------------------------


@router.post(
    "/internal/daymind/changes",
    response_model=InternalResponse,
    summary="接收 DayMind CRUD 变更并去重入队（P2-02）",
)
async def ingest_daymind_changes(payload: DayMindChangesRequest) -> InternalResponse:
    """create/update/delete/reschedule 事件无损入队；失败不写 seen，可重放。"""
    from app.services import daymind_changes

    data = await daymind_changes.get_daymind_change_service().apply_changes(
        [change.model_dump() for change in payload.changes]
    )
    logger.info(
        "收到 DayMind ChangeLog：scanned=%s created=%s dedup=%s failed=%s",
        data.get("scanned"), data.get("created"), data.get("deduplicated"),
        data.get("failed"),
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# H3-02 恢复：checkpoint 短视图 / waiting_input 重挂（Java 执行层调用）
# ---------------------------------------------------------------------------


@task_router.get(
    "/internal/tasks/{task_id}/recovery/checkpoint",
    response_model=InternalResponse,
    summary="读取任务 checkpoint 短视图（H3-02）",
)
async def get_recovery_checkpoint(
    task_id: Annotated[int, Path(description="任务 ID")],
    source_run_id: Annotated[str, Query(description="源 run_id（task_runs.run_id）")],
) -> InternalResponse:
    """只读 checkpoint 短视图；不存在返回 404，由 Java 资格判定 fail-closed。"""
    data = await recovery.checkpoint_view(task_id, source_run_id)
    return InternalResponse(data=data)


@task_router.post(
    "/internal/tasks/{task_id}/recovery/rehang",
    response_model=InternalResponse,
    summary="waiting_input 重新挂起 plan/clarify（H3-02）",
)
async def post_recovery_rehang(
    payload: RecoveryRehangRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """仅 ``waiting_input_rehang``：重发 plan/clarify 卡并置 waiting_input，不 resume。"""
    logger.info(
        "收到恢复重挂：task_id=%s source_run_id=%s target_run_id=%s policy=%s",
        task_id,
        payload.source_run_id,
        payload.target_run_id,
        payload.policy,
    )
    data = await recovery.rehang(
        task_id=task_id,
        source_run_id=payload.source_run_id,
        target_run_id=payload.target_run_id,
        recovery_id=payload.recovery_id,
        policy=payload.policy,
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# SE-7B / D58 运行中插话（步骤边界注入；无新 WS 事件）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/steer",
    response_model=InternalResponse,
    summary="转发运行中插话给 Python（SE-7B / D58）",
)
async def submit_task_steer(
    payload: TaskSteerRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """受理插话入缓冲；真正注入在 ReAct 步骤边界（禁 mid-token）。"""
    from app.core import steer

    data = await steer.submit_steer(
        task_id=task_id,
        client_message_id=payload.client_message_id,
        queue_id=payload.queue_id,
        version=payload.version,
        payload=payload.payload,
        session_id=payload.session_id,
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 操作许可回执（高风险工具单步确认）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/{task_id}/permission",
    response_model=InternalResponse,
    summary="转发用户对高风险工具的执行许可",
)
async def submit_task_permission(
    payload: TaskPermissionRequest,
    task_id: Annotated[int, Path(description="任务 ID")],
) -> InternalResponse:
    """把用户决定交给等待中的工具调用。

    V2-A1：回执必须带 ``tool/args_hash/policy_version``（以及 Java 必带的 ``run_id``），
    Python 与挂起记录复核；不符 → 409 且**不执行**。
    无等待请求/已超时 → 404（多半已超时）；已决同决定 → 幂等 200；异决定 → 409。
    """
    resolution = await orchestrator.resolve_tool_permission_checked(
        task_id=task_id,
        request_id=payload.request_id,
        decision=payload.decision,
        tool=payload.tool,
        args_hash=payload.args_hash,
        policy_version=payload.policy_version,
        run_id=payload.run_id,
    )
    if resolution == orchestrator.PermissionResolution.NOT_FOUND:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            "没有等待中的许可请求（可能已超时或任务已结束）",
            http_status=404,
        )
    if resolution == orchestrator.PermissionResolution.CONFLICT:
        # 冻结码表无“审批冲突”，复用 40901 + HTTP 409（不扩充码表语义）。
        raise ApiError(
            ErrorCode.ACCOUNT_EXISTS,
            "许可回执与挂起请求不匹配（工具/参数/策略版本不一致或决定冲突），已拒绝执行",
            http_status=409,
        )
    logger.info(
        "收到操作许可回执：task_id=%s decision=%s resolution=%s",
        task_id,
        payload.decision,
        resolution.value,
    )
    return InternalResponse(data={"resolved": True, "resolution": resolution.value})
