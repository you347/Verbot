"""Verbot Java -> Python 内部接口：快照/Effect/MCP/会话压缩/学习运维域（自 internal.py 拆分，2026-12-21）。"""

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
    TaskPermissionRequest,
    TaskPlanDecisionRequest,
    TaskSteerRequest,
    TeamPlanRequest,
    TeamRunRequest,
)

logger = logging.getLogger(__name__)

from app.routers.internal.common import logger, router, task_router  # noqa: F401


# ---------------------------------------------------------------------------
# Wave 2：AG-4 工作区快照只读证据（Java 公共 /tasks/{task_id}/changes 的数据源）
# ---------------------------------------------------------------------------


@task_router.get(
    "/tasks/{task_id}/snapshots",
    response_model=InternalResponse,
    summary="列出任务 AG-4 checkpoint（只读，Wave 2）",
)
async def list_task_snapshots_endpoint(
    task_id: Annotated[int, Path(description="任务 ID")],
    workspace_path: Annotated[
        str,
        Query(
            min_length=1,
            max_length=500,
            description="任务工作区绝对路径（Java 从 tasks.workspace_path 读取）",
        ),
    ],
    limit: Annotated[
        int,
        Query(ge=1, le=50, description="返回条数上限（1-50）"),
    ] = 20,
) -> InternalResponse:
    """按 created_at 倒序列出 checkpoint 摘要。

    ``ag_snapshot_enabled=false`` 时返回 200 + ``available=false`` +
    ``reason_code=snapshot_disabled``（不构造 manager）；任务目录存在但 manifest
    全部来自其他 workspace 时 fail-closed 409 ``workspace_mismatch``。
    """
    from app.services import change_evidence

    data = change_evidence.list_task_snapshots(
        task_id=task_id,
        workspace_path=workspace_path,
        limit=limit,
    )
    logger.info(
        "收到快照列表请求：task_id=%s available=%s checkpoints=%s truncated=%s",
        task_id,
        data.get("available"),
        len(data.get("checkpoints") or []),
        data.get("truncated"),
    )
    return InternalResponse(data=data)


@task_router.get(
    "/tasks/{task_id}/snapshots/{checkpoint_id}",
    response_model=InternalResponse,
    summary="读取单 checkpoint 的文件与 Diff（只读，Wave 2）",
)
async def get_task_snapshot_endpoint(
    task_id: Annotated[int, Path(description="任务 ID")],
    checkpoint_id: Annotated[str, Path(description="checkpoint ID（cp_...）")],
    workspace_path: Annotated[
        str,
        Query(
            min_length=1,
            max_length=500,
            description="任务工作区绝对路径（Java 从 tasks.workspace_path 读取）",
        ),
    ],
    path: Annotated[
        Optional[str],
        Query(max_length=1000, description="可选：只取该文件的相对路径（POSIX）"),
    ] = None,
    context_lines: Annotated[
        int,
        Query(ge=0, le=10, description="unified diff 上下文行数（0-10）"),
    ] = 3,
    max_chars: Annotated[
        int,
        Query(ge=1, le=500_000, description="diff 字符上限（1-500000）"),
    ] = 200_000,
) -> InternalResponse:
    """只读单 checkpoint diff；flag 关闭返回 404；workspace 不一致 409。"""
    from app.services import change_evidence

    data = change_evidence.get_task_snapshot(
        task_id=task_id,
        checkpoint_id=checkpoint_id,
        workspace_path=workspace_path,
        path=path,
        context_lines=context_lines,
        max_chars=max_chars,
    )
    logger.info(
        "收到快照详情请求：task_id=%s checkpoint_id=%s files=%s truncated=%s",
        task_id,
        checkpoint_id,
        len(data.get("files") or []),
        data.get("truncated"),
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# Effect dead 人工重放（D1 自动补偿的显式入口）
# ---------------------------------------------------------------------------


@task_router.post(
    "/effects/dead/replay",
    response_model=InternalResponse,
    summary="人工重放 dead effect（D1 自动补偿 + R6 即时重发）",
)
async def replay_dead_effects(
    request: Request,
    payload: Optional[DeadReplayRequest] = None,
) -> InternalResponse:
    """把 ``dead`` 行改回 ``pending`` 并**立即** drain 一轮（P5/R6）。

    鉴权与其他内部路由一致（``X-Internal-Key``，见 ``require_internal_task_key``）。
    ``force`` 默认 true（人工可反复重放）；``kind='notify'`` 始终不重放（M-4）。

    返回 ``replayed``（本次改回 pending 的条数）与 ``attempted``（本轮 drain
    实际处理条数）。handler 表复用启动期装配结果（``app.state.effect_handlers``）。
    """
    from app.core.effects import get_effect_queue

    handlers = getattr(request.app.state, "effect_handlers", None)
    if not handlers:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "Effect 队列未初始化，无法重放",
            http_status=503,
        )

    request_body = payload or DeadReplayRequest()
    limit = 50 if request_body.limit is None else request_body.limit
    queue = get_effect_queue()
    replayed = await queue.retry_dead(limit=limit, force=request_body.force)
    attempted = 0
    if replayed:
        attempted = await queue.drain(handlers, replay_notify=False)
    logger.info(
        "收到 dead effect 重放请求：force=%s limit=%s replayed=%s attempted=%s",
        request_body.force,
        limit,
        replayed,
        attempted,
    )
    return InternalResponse(data={"replayed": replayed, "attempted": attempted})


# ---------------------------------------------------------------------------
# MCP 连接测试（Java「测试连接」按钮，2026-12-11）
# ---------------------------------------------------------------------------


@router.post(
    "/mcp/test",
    response_model=InternalResponse,
    summary="测试 MCP 服务器连接并拉取工具目录",
)
async def test_mcp_server(payload: McpTestRequest) -> InternalResponse:
    """按 Java 下发的（已解密）env/headers 建连 + ``tools/list``，**不注册工具**。

    任何失败都归一化为 ``{ok:false, error}``（HTTP 200），便于 Java 落库
    ``last_status/last_error``；错误文本截断且不含凭据。
    """
    from app.mcp import runtime as mcp_runtime

    data = await mcp_runtime.test_mcp_server(payload)
    logger.info(
        "MCP 连接测试完成：name=%s ok=%s tools=%s",
        payload.name,
        data.get("ok"),
        len(data.get("tools") or []),
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# 会话上下文压缩（用户手动「压缩当前对话」，Java 鉴权后转发）
# ---------------------------------------------------------------------------


class SessionCompactRequest(BaseModel):
    """压缩请求：Java 已知的归属信息 + 保留条数。"""

    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(ge=1, description="会话所属用户")
    agent_id: int = Field(ge=1, description="会话绑定的 Agent")
    keep_recent: int = Field(default=4, ge=0, le=50, description="压缩后保留的最近原文条数")


@router.post(
    "/sessions/{session_id}/compact",
    response_model=InternalResponse,
    summary="压缩指定会话的短期记忆并落摘要",
)
async def compact_session_context(
    session_id: Annotated[str, Path(description="会话标识")],
    payload: SessionCompactRequest,
) -> InternalResponse:
    """把更早的短期记忆压成摘要：规则优先，必要时补一次模型摘要，随后重写并落库。"""
    from app.context.session_compact import compact_session  # noqa: WPS433

    result = await compact_session(
        user_id=payload.user_id,
        agent_id=payload.agent_id,
        session_id=session_id,
        keep_recent=payload.keep_recent,
    )
    logger.info(
        "会话压缩请求完成：session=%s strategy=%s before=%s after=%s",
        session_id,
        result.strategy,
        result.before_tokens,
        result.after_tokens,
    )
    return InternalResponse(data={**result.to_payload(), "summary": result.summary})


# ---------------------------------------------------------------------------
# LA-15 学习适应运维：效用衰减作业 + 运行时状态（Java 定时作业 / 运维调用）
# ---------------------------------------------------------------------------


@router.post(
    "/internal/learning/decay",
    response_model=InternalResponse,
    summary="私有记忆效用衰减作业（LA-15）",
)
async def learning_decay(payload: Optional[LearningDecayRequest] = None) -> InternalResponse:
    """对 agent_memories 应用 90 天半衰期衰减（写权归 Python；共享记忆由 Java 作业处理）。"""
    request = payload if payload is not None else LearningDecayRequest()
    data = await learning.decay_private_utilities(
        min_days=float(request.min_days),
        max_rows=int(request.max_rows),
    )
    logger.info(
        "私有记忆效用衰减作业完成：scanned=%s updated=%s skipped=%s",
        data.get("scanned"),
        data.get("updated"),
        data.get("skipped"),
    )
    return InternalResponse(data=data)


@router.get(
    "/internal/learning/runtime-state",
    response_model=InternalResponse,
    summary="学习适应运行时状态（LA-15 自动降级作业查询）",
)
async def learning_runtime_state() -> InternalResponse:
    """返回当前模式与运行时降级覆盖（只读；供 Java 作业判断是否处于 enforce）。"""
    override = await learning.refresh_runtime_override()
    return InternalResponse(
        data={
            "learning_feedback_enabled": bool(settings.learning_feedback_enabled),
            "utility_rerank_mode": str(settings.memory_utility_rerank_mode),
            "hybrid_mode": str(settings.memory_hybrid_mode),
            "override": override,
        }
    )
