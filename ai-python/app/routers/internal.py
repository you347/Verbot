"""本文件用途
------------
Java → Python 内部接口路由（``/api/v1/**``），仅允许 Java 服务携带
``X-Internal-Key`` 调用，不对外暴露。

依据契约
--------
- ``contracts/openapi/python-internal.yaml``（唯一真源）
  - ``POST /api/v1/tasks/execute``              文档 12.1 任务执行
  - ``POST /api/v1/tasks/{task_id}/stop``       文档 12.2 停止任务
  - ``POST /api/v1/agents/{agent_id}/start``    文档 12.3 启动 Agent
  - ``POST /api/v1/agents/{agent_id}/stop``     文档 12.4 停止 Agent
  - ``POST /api/v1/tasks/{task_id}/input``      文档 12.5 用户输入回复
  - 全局 securityScheme ``internalKey``：请求头 ``X-Internal-Key``
- ``doc/电子规划/p1/P1落地设计.md`` §九（两条鉴权通道彻底分离）、``doc/安全沙箱设计.md`` §五（密钥只从环境变量读）

主要责任模块
------------
routers 层；业务实现委托给 ``app/core/orchestrator.py``。

说明
----
P0 为工程准备阶段，编排能力属 ``TODO(P1)``。orchestrator 的占位方法抛
``NotImplementedYetError``，由 app/main.py 统一转为 HTTP 501 + 统一响应体，
**不返回伪造的成功结果**（doc/多Agent执行计划.md §1.4 第 1 条）。
"""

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

# ---------------------------------------------------------------------------
# 内部密钥校验（internalKey）
# ---------------------------------------------------------------------------


#: 内部密钥请求头（两条通道共用同一 header，值不同）。
InternalKeyHeader = Annotated[
    Optional[str],
    Header(
        alias="X-Internal-Key",
        description="Java 与 Python 的内部共享密钥；任务通道与回调通道各一把",
    ),
]


def _verify_internal_key(
    request: Request,
    provided: Optional[str],
    domain_key: SecretStr,
    channel: str,
) -> None:
    """校验收到的 ``X-Internal-Key`` 是否属于 ``domain_key`` 所指通道（M-04 密钥分域）。

    ``domain_key`` 留空时回退 ``settings.internal_key``（兼容尚未拆分的旧部署）；
    对应域配置了专属钥匙后，主密钥不再能调用该域端点——泄漏一把只影响一个域。
    比较使用 ``hmac.compare_digest`` 常量时间；日志中绝不打印密钥明文。

    P1（M-04）：密钥正确还不够——来源必须是回环或私网（Docker 容器网段），
    公网来源直接拒绝。这样即便密钥经日志/崩溃转储泄露，外部主机也无法直接调用。
    """
    expected = domain_key.get_secret_value() or settings.internal_key.get_secret_value()
    if not expected:
        logger.error("拒绝内部调用：%s密钥未配置（请参考 ai-python/.env.example）", channel)
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "服务器内部错误",
            http_status=500,
        )
    if not provided or not hmac.compare_digest(provided, expected):
        raise ApiError(ErrorCode.FORBIDDEN, "无权限访问", http_status=403)
    _ensure_internal_source(request)


async def require_internal_task_key(
    request: Request,
    x_internal_key: InternalKeyHeader = None,
) -> None:
    """任务/执行通道：可下发执行、停止/恢复任务、转发许可、执行只读终端命令。"""
    _verify_internal_key(request, x_internal_key, settings.internal_task_key, "任务通道")


async def require_internal_callback_key(
    request: Request,
    x_internal_key: InternalKeyHeader = None,
) -> None:
    """回调/辅助通道：记忆检索与索引、会话压缩、集成状态、Agent 草稿等。

    刻意不包含任务执行类端点，避免该钥匙泄漏后被用来驱动 Agent。
    """
    _verify_internal_key(request, x_internal_key, settings.internal_callback_key, "回调通道")


#: TestClient 的 ``client.host`` 是 "testclient"，不是可解析 IP；localhost 同理按回环处理。
_LOOPBACK_HOST_ALIASES = frozenset({"localhost", "testclient"})


def _internal_source_allowed(host: str) -> bool:
    """来源是否允许：回环、或（开关打开时的）私网/链路本地地址。"""
    if host in _LOOPBACK_HOST_ALIASES:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    if settings.internal_allow_private_network:
        return ip.is_private or ip.is_link_local
    return False


def _ensure_internal_source(request: Request) -> None:
    host = request.client.host if request.client else ""
    if _internal_source_allowed(host):
        return
    logger.warning(
        "拒绝内部调用：来源 %s 不在允许范围（回环/私网）；密钥正确也不放行",
        host or "<unknown>",
    )
    raise ApiError(ErrorCode.FORBIDDEN, "无权限访问", http_status=403)


# 路由分域（M-04 / 内部 API 按域拆分）：同一 ``/api/v1`` 前缀下按用途挂不同钥匙。
# - ``task_router``：任务/执行域（下发、停止、恢复、计划决策、许可、终端、快照等）
# - ``router``     ：回调/辅助域（记忆、会话压缩、集成、DayMind 变更等）
task_router = APIRouter(
    prefix="/api/v1",
    tags=["internal"],
    dependencies=[Depends(require_internal_task_key)],
)

router = APIRouter(
    prefix="/api/v1",
    tags=["internal"],
    dependencies=[Depends(require_internal_callback_key)],
)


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


# ---------------------------------------------------------------------------
# 记忆语义检索（P3 / T38）
# ---------------------------------------------------------------------------


@router.post(
    "/memories/search",
    response_model=InternalResponse,
    summary="语义检索记忆（ChromaDB + 百炼嵌入）",
)
async def search_memories(payload: MemorySearchRequest) -> InternalResponse:
    """按自然语言查询做**语义检索**，供 Java 对外代理（P3 验收第 4 条）。

    - ``scope=global``：用户共享 collection（``global_memory``）；
    - ``scope=agent``：指定 Agent 的私有 collection（``agent_memory``），``agent_id`` 必填；
    - Chroma/嵌入不可用时**抛错**，绝不降级为关键词匹配。
    """
    from app.core import memory

    text = (payload.query or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "语义检索需要非空查询文本", http_status=400)
    if not 1 <= payload.top_k <= 20:
        raise ApiError(ErrorCode.PARAM_INVALID, "top_k 必须在 1-20 之间", http_status=400)

    if payload.scope == "agent":
        if payload.agent_id is None:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "scope=agent 时必须提供 agent_id",
                http_status=400,
            )
        hits = await memory.search_agent_memories(
            user_id=payload.user_id,
            agent_id=payload.agent_id,
            query=text,
            top_k=payload.top_k,
        )
    else:
        hits = await memory.search_global_memories(
            user_id=payload.user_id,
            query=text,
            top_k=payload.top_k,
        )

    logger.info(
        "语义检索完成：user_id=%s scope=%s agent_id=%s top_k=%s hits=%d",
        payload.user_id,
        payload.scope,
        payload.agent_id,
        payload.top_k,
        len(hits),
    )
    items = [
        {
            "memory_id": int(hit.get("source_id") or 0),
            "memory_type": hit.get("memory_type"),
            "agent_id": hit.get("agent_id"),
            "content": hit.get("content") or "",
            "distance": hit.get("distance"),
        }
        for hit in hits
    ]
    return InternalResponse(data={"items": items})


# ---------------------------------------------------------------------------
# 共享记忆向量同步（CLC-R1 / R1-A，01 §4.3）
# ---------------------------------------------------------------------------

#: 单条同步正文上限（契约冻结：超限拒绝，不截断冒充完整）。
MEMORY_VECTOR_SYNC_MAX_CONTENT = 2000


class MemoryVectorSyncRequest(BaseModel):
    """Java 向量同步 worker 的请求体（python-internal.yaml#MemoryVectorSyncRequest）。"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(ge=1)
    memory_id: int = Field(ge=1)
    action: Literal["upsert", "delete"]
    content_version: int = Field(ge=1)
    content: Optional[str] = None
    category: Optional[str] = None
    dedupe_key: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _validate_content_by_action(self) -> "MemoryVectorSyncRequest":
        if self.action == "upsert":
            if self.content is None or not self.content.strip():
                raise ValueError("upsert 必须带非空 content")
            if len(self.content) > MEMORY_VECTOR_SYNC_MAX_CONTENT:
                raise ValueError(
                    f"content 超过 {MEMORY_VECTOR_SYNC_MAX_CONTENT} 字符，拒绝同步"
                )
        elif self.content not in (None, ""):
            raise ValueError("delete 不允许携带 content")
        return self


@router.post(
    "/memories/global/vector-sync",
    response_model=InternalResponse,
    summary="共享记忆向量同步（upsert/delete，CLC-R1 / R1-A）",
)
async def sync_global_memory_vector(payload: MemoryVectorSyncRequest) -> InternalResponse:
    """把共享记忆的当前状态同步到 ChromaDB 与 ``memory_vectors``。

    - 以 ``memory_vectors.source_version`` 做单调校验：入参版本更低返回 stale；
    - upsert 写 metadata ``memory_type/user_id/source_id/source_version``；
    - delete 删除 Chroma 向量并软标记 ``memory_vectors.is_deleted=1``；
    - 同版本重复调用幂等；所有失败显式抛出（500），不静默成功。
    """
    from app.core import memory

    result = await memory.sync_global_memory_vector(
        user_id=payload.user_id,
        memory_id=payload.memory_id,
        action=payload.action,
        content_version=payload.content_version,
        content=payload.content,
        category=payload.category,
    )
    logger.info(
        "共享记忆向量同步完成：user_id=%s memory_id=%s action=%s version=%s applied=%s stale=%s",
        payload.user_id,
        payload.memory_id,
        payload.action,
        payload.content_version,
        result.get("applied"),
        result.get("reason") == "stale",
    )
    return InternalResponse(data=result)


# ---------------------------------------------------------------------------
# 共享长期记忆重建索引（P3 / W3-C）
# ---------------------------------------------------------------------------


@router.post(
    "/memories/reindex",
    response_model=InternalResponse,
    summary="重建共享长期记忆向量索引（幂等）",
)
async def reindex_memories(payload: MemoryReindexRequest) -> InternalResponse:
    """按 Java 下发的**全文**补建共享长期记忆向量（历史数据重建入口）。

    - 只处理 Java 已落库的 ``global_memories.id``（Python 不直连该表，ADR §5 铁律 1）；
    - 参数非法（空 items / 超 100 条 / 非法项）一律 400，不做静默截断；
    - Chroma / 嵌入不可用时按 500 上报，**不降级为关键词**、**不伪造 indexed**；
    - 幂等由 ``memory.reindex_global_memories`` 的 ``existing_vector_ids`` 过滤保证：
      已存在的 ``chroma_id`` 计入 ``skipped``，重复调用 ``indexed=0``。
    """
    from app.core import memory

    if not payload.items:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"items 不能为空（1-{MEMORY_REINDEX_MAX_ITEMS} 条）",
            http_status=400,
        )
    if len(payload.items) > MEMORY_REINDEX_MAX_ITEMS:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"items 最多 {MEMORY_REINDEX_MAX_ITEMS} 条",
            http_status=400,
        )

    items: list[dict[str, object]] = []
    for index, item in enumerate(payload.items):
        content = (item.content or "").strip()
        if item.memory_id <= 0 or not content:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"items[{index}] 非法：memory_id 必须大于 0 且 content 不能为空",
                http_status=400,
            )
        items.append(
            {"memory_id": item.memory_id, "content": content, "category": item.category}
        )

    try:
        result = await memory.reindex_global_memories(payload.user_id, items=items)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - 重建失败必须显式上报，禁止降级
        logger.error(
            "共享长期记忆重建索引失败（Chroma 不可用）：user_id=%s type=%s",
            payload.user_id,
            type(exc).__name__,
        )
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"向量重建不可用（Chroma）：{type(exc).__name__}",
            http_status=500,
        ) from exc

    logger.info(
        "共享长期记忆重建索引完成：user_id=%s indexed=%s skipped=%s degraded=%s",
        payload.user_id,
        result.get("indexed"),
        result.get("skipped"),
        result.get("degraded"),
    )
    return InternalResponse(
        data={
            "indexed": int(result.get("indexed") or 0),
            "skipped": int(result.get("skipped") or 0),
            "collection_name": result.get("collection_name"),
            "degraded": bool(result.get("degraded")),
        }
    )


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


__all__ = [
    "require_internal_callback_key",
    "require_internal_task_key",
    "router",
    "task_router",
]