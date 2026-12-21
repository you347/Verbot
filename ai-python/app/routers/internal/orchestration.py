"""Verbot Java -> Python 内部接口：多 Agent 编排/团队/通信域（自 internal.py 拆分，2026-12-21）。"""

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
# M1-E 多 Agent 编排（管理者 + worker）
# ---------------------------------------------------------------------------


async def _run_supervisor_background(payload: SupervisorTaskRequest) -> None:
    """后台执行多 Agent 编排，异常只记日志（不冒泡到 HTTP 层）。

    编排含多次 LLM 调用（各 worker 的 ReAct 循环 + 管理者汇总），耗时可能远超
    Java 侧 30s 的 readTimeout；故必须与 HTTP 响应解耦，否则调用方必然超时。
    子任务/父任务状态由 ``run_supervisor_task`` 内部回调 Java 更新。
    """
    try:
        await orchestrator.run_supervisor_request(payload)
    except Exception:  # noqa: BLE001 - 后台任务不得让异常逃逸
        logger.exception("多 Agent 编排后台执行失败：parent_task_id=%s", payload.parent_task_id)


@task_router.post(
    "/tasks/supervisor",
    response_model=InternalResponse,
    summary="多 Agent 编排：管理者汇总 + 子任务 worker（M1-E）",
)
async def run_supervisor(
    payload: SupervisorTaskRequest,
    background_tasks: BackgroundTasks,
) -> InternalResponse:
    """触发多 Agent 编排闭环（M1-H 阻塞 A）。

    Java 侧已依据子任务描述建好 ``tasks`` 行（``parent_task_id`` 非空，见阻塞 D），
    此处仅下发子任务 ``task_id`` 与各 Agent 配置；编排委托给
    ``orchestrator.run_supervisor_task``（调度器排程 → 参数化 worker 并行 → 管理者汇总）。

    **异步语义**：立即返回 ``executing``，编排在后台跑；进度经 WS 与 Java 回调推送。
    """
    logger.info(
        "收到多 Agent 编排请求：parent_task_id=%s subtasks=%s",
        payload.parent_task_id,
        len(payload.subtasks),
    )
    background_tasks.add_task(_run_supervisor_background, payload)
    return InternalResponse(
        data={
            "parent_task_id": payload.parent_task_id,
            "subtasks": [
                {
                    "task_id": item.task_id,
                    "agent_id": item.agent_id,
                    "description": item.description,
                }
                for item in payload.subtasks
            ],
            "status": "executing",
        }
    )


# ---------------------------------------------------------------------------
# WB-7A Stage A 自动拆解（Leader LLM 生成 2~4 个子任务方案；零副作用）
# ---------------------------------------------------------------------------


@task_router.post(
    "/tasks/decompose",
    response_model=InternalResponse,
    summary="自动拆解：Leader LLM 生成子任务方案（WB-7A，零副作用）",
)
async def decompose_task_endpoint(payload: DecomposeTaskRequest) -> InternalResponse:
    """按父任务输入 + 当前用户 Agent 简目生成候选子任务方案（Q-D1 已批准）。

    - 一次请求只调一次 LLM（超时/失败即 502，不无限重试）；
    - **零副作用**：不写 tasks/task_runs/task_mandates/conversation_logs、
      不执行工具、不回调 Java（Q-D2）；用户确认前不会触发 ``/tasks/supervisor``；
    - 校验失败 400/422，上游失败 502；错误信息不含 prompt/密钥。

    路径说明：本服务全部内部接口沿用既有 ``/api/v1/**`` + ``X-Internal-Key`` 通道
    （见 ``contracts/openapi/python-internal.yaml``）；卡 §3.2 的
    ``/internal/tasks/decompose`` 为语义名，实际挂载点为 ``/api/v1/tasks/decompose``。
    """
    from app.services.decompose import AgentProfile, decompose_task

    agents = [
        AgentProfile(
            agent_id=agent.agent_id,
            name=agent.name,
            description=agent.description,
            tools=tuple(agent.tools),
        )
        for agent in payload.agents
    ]
    plans = await decompose_task(
        input_text=payload.input_text,
        agents=agents,
        max_subtasks=payload.max_subtasks,
        instruction=payload.instruction,
    )
    logger.info(
        "收到自动拆解请求：parent_task_id=%s user_id=%s max_subtasks=%s subtasks=%d agents=%d",
        payload.parent_task_id,
        payload.user_id,
        payload.max_subtasks,
        len(plans),
        len(agents),
    )
    return InternalResponse(
        data={
            "subtasks": [
                {
                    "agent_id": plan.agent_id,
                    "description": plan.description,
                    "depends_on": list(plan.depends_on),
                    "reason": plan.reason,
                }
                for plan in plans
            ]
        }
    )


# ---------------------------------------------------------------------------
# WB-14 Stage C1 团队方案（Leader LLM 生成 team_plan_v1；零副作用）
# ---------------------------------------------------------------------------


@task_router.post(
    "/internal/tasks/{task_id}/team-plan",
    response_model=InternalResponse,
    summary="团队方案：Leader LLM 生成 team_plan_v1（WB-14，零副作用）",
)
async def generate_team_plan_endpoint(
    task_id: Annotated[int, Path(gt=0, description="父任务 ID（仅顶层任务）")],
    payload: TeamPlanRequest,
) -> InternalResponse:
    """按父任务输入 + Agent 简目 + 父剩余预算生成 ``team_plan_v1`` 草案（C-D1..D11）。

    - 一次请求只调一次 LLM（超时/失败即 502，不无限重试）；
    - **零副作用**：不写 tasks/task_runs/task_mandates/work_reports/conversation_logs，
      不执行工具、不回调 Java；确认前不会创建任何子任务；
    - ``ag_team_enabled=false`` 时返回 HTTP 400 + 冻结码 40001，message = ``team_disabled``；
    - 校验失败 400/422，上游失败 502；错误信息不含 prompt/密钥。

    路径按 WB-14 卡 §2 冻结为 ``/api/v1/internal/tasks/{task_id}/team-plan``
    （与既有 ``/api/v1/**`` 内部通道同一 X-Internal-Key 鉴权）。
    """
    from app.services.team_plan import AgentProfile, generate_team_plan

    if payload.parent_task_id != task_id:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "parent_task_id 与路径 task_id 不一致",
            http_status=400,
        )
    agents = [
        AgentProfile(
            agent_id=agent.agent_id,
            name=agent.name,
            description=agent.description,
            tools=tuple(agent.tools),
        )
        for agent in payload.agents
    ]
    plan = await generate_team_plan(
        input_text=payload.input_text,
        agents=agents,
        remaining_budget=payload.remaining_budget,
        instruction=payload.instruction,
    )
    logger.info(
        "收到团队方案请求：parent_task_id=%s user_id=%s members=%d agents=%d budget=%s",
        payload.parent_task_id,
        payload.user_id,
        len(plan.members),
        len(agents),
        payload.remaining_budget,
    )
    return InternalResponse(data={"team_plan": plan.to_dict()})


# ---------------------------------------------------------------------------
# WB-15 Stage C1 团队执行（调度既有成员 run；不新建 run/task/mandate）
# ---------------------------------------------------------------------------


@task_router.post(
    "/internal/tasks/{task_id}/team-run",
    response_model=InternalResponse,
    summary="团队执行：调度 WB-14 已创建的成员 run（WB-15）",
)
async def start_team_run_endpoint(
    task_id: Annotated[int, Path(gt=0, description="父任务 ID（仅顶层任务）")],
    payload: TeamRunRequest,
) -> InternalResponse:
    """按依赖/并发/超时调度既有成员 run，父任务保留汇总（不新建任何实体）。

    - ``ag_team_enabled=false`` → HTTP 400 + ``team_disabled``（旧路径零差异）；
    - 只接受 WB-14 已创建的成员 ``{task_id, run_id, depends_on...}``；成员执行经 Java
      内部端点 ``/api/v1/internal/tasks/{task_id}/runs/{run_id}/execute``（幂等）；
    - 立即返回 ``executing``（runner 在后台跑，终态由既有 callback 写父 ``result_summary``）；
    - 同一父任务重复调用幂等（``already_running=true``，不重复启动）。
    """
    from app.services.team_run import start_team_run

    if payload.parent_task_id != task_id:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "parent_task_id 与路径 task_id 不一致",
            http_status=400,
        )
    data = start_team_run(payload)
    logger.info(
        "收到团队执行请求：parent_task_id=%s user_id=%s members=%d already_running=%s",
        payload.parent_task_id,
        payload.user_id,
        len(payload.members),
        data.get("already_running"),
    )
    return InternalResponse(data=data)


# ---------------------------------------------------------------------------
# M1-D 通信中心（8 步流程）
# ---------------------------------------------------------------------------


@task_router.post(
    "/comm/messages",
    response_model=InternalResponse,
    summary="通信中心转发：8 步流程（M1-D）",
)
async def dispatch_comm_message(payload: CommMessageRequest) -> InternalResponse:
    """触发通信中心 8 步流程（M1-H 阻塞 A）。

    ```
    工作区隔离 → 权限 → 共享记忆命中 → 去重/复用 → 规则放行｜转管理者 →
    转发 → Schema 校验 → 通信日志 → 按需回写共享记忆
    ```

    使用 ``get_communication_hub``（默认注入 Java 回调上报器、工作区注册表、
    管理者审批器）；``write_back=True`` 时经 ``CommunicationHub`` 的第 8 步按需回写
    ``agent_memories``（ADR §5 允许 Python 直写该表）。
    """
    from app.core.comm.hub import build_communication_hub
    from app.core.comm.message import AgentMessage

    if payload.write_back and payload.user_id is None:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "write_back=true 时必须提供 user_id 以归属共享记忆",
            http_status=400,
        )
    hub = build_communication_hub(write_back=payload.write_back, user_id=payload.user_id)
    message = AgentMessage(
        workspace_id=payload.workspace_id,
        sender_agent_id=payload.sender_agent_id,
        recipient_agent_id=payload.recipient_agent_id,
        message_type=payload.message_type,
        task_id=payload.task_id,
        request_id=payload.request_id,
        purpose=payload.purpose,
        info_scope=payload.info_scope,
        body=payload.body,
        priority=payload.priority,
        token_budget=payload.token_budget,
    ).stamp_created()
    logger.info(
        "收到通信请求：dedup_key=%s type=%s sender=%s recipient=%s",
        message.ensure_dedup_key(),
        message.message_type,
        message.sender_agent_id,
        message.recipient_agent_id,
    )
    result = await hub.send(message, chain=payload.chain)
    return InternalResponse(
        data={
            "outcome": result.outcome,
            "status": result.status,
            "reason": result.reason,
            "steps": result.steps,
            "reported": result.reported,
            "used_llm": result.used_llm,
            "response": result.response.model_dump() if result.response else None,
        }
    )
