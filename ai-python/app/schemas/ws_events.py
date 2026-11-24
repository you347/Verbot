"""本文件用途
------------
Verbot WebSocket 事件的「字段唯一映射层」：把 ``contracts/ws/events.md`` 中
6 个事件（agent_status / task_progress / conversation_message / notification /
plan_review / tts_request）逐字落为 pydantic 模型，并提供构造信封的 helper。

依据契约
--------
- ``contracts/ws/events.md``（唯一真源）
  - §3 消息通用格式：``{ "type", "timestamp", "data" }``
  - §4 事件总表
  - §5.1 ~ §5.6 逐条事件 data 字段定义
  - §6 断线重连退避序列 ``[1000,2000,4000,8000,16000,30000]``，最多 10 次
- ``doc/架构决策记录.md`` §7（命名规范 snake_case，D5）；``contracts/ws/events.md`` §1（端点/归属）

主要责任模块
------------
- ``app/routers/ws.py``（连接管理与推送）
- ``app/core/state.py``、``app/core/orchestrator.py``（状态变更时构造事件）

设计要点
--------
1. 所有 data 模型启用 ``extra="forbid"``：多写字段会直接报错，
   从机制上保证与契约「逐字对齐」，避免悄悄漂移。
2. ``timestamp`` 统一按契约格式 ``yyyy-MM-ddTHH:mm:ss.SSSZ``（UTC）生成。
3. ``tts_request`` 的 payload 于 2026-10-05 冻结为 ``agent_id`` + ``text``
   + ``session_id`` 三字段最小集；P4.5（2026-11-03）追加 ``scene`` 四值枚举
   （``error`` / ``waiting_input`` / ``done`` / ``status_change``），
   ``session_id`` 改为真实会话 ID。本模型逐字对齐契约 §5.6。
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# 契约常量
# ---------------------------------------------------------------------------

#: 心跳间隔（秒）—— contracts/ws/events.md §2
HEARTBEAT_INTERVAL_SECONDS = 30

#: 断线重连指数退避序列（毫秒）—— contracts/ws/events.md §6（前端使用）
RECONNECT_BACKOFF_MS: tuple[int, ...] = (1000, 2000, 4000, 8000, 16000, 30000)

#: 最大重连次数 —— contracts/ws/events.md §6
RECONNECT_MAX_RETRIES = 10

#: Agent 运行时状态枚举 —— contracts/ws/events.md §5.1
AGENT_STATUS_VALUES = ("idle", "running", "waiting_input", "error", "done")

AgentStatus = Literal["idle", "running", "waiting_input", "error", "done"]
MessageRole = Literal["user", "assistant", "system", "tool"]
NotificationPriority = Literal["high", "normal", "low"]

#: TTS 播报场景枚举 —— contracts/ws/events.md §5.6（P4.5/T44-R1）
TTS_SCENE_VALUES = ("error", "waiting_input", "done", "status_change")
TtsScene = Literal["error", "waiting_input", "done", "status_change"]


class WsMessageType(str, Enum):
    """``type`` 字段的 6 个取值（contracts/ws/events.md §4）。"""

    AGENT_STATUS = "agent_status"
    TASK_PROGRESS = "task_progress"
    CONVERSATION_MESSAGE = "conversation_message"
    NOTIFICATION = "notification"
    PLAN_REVIEW = "plan_review"
    TTS_REQUEST = "tts_request"
    #: 高风险工具执行前的许可请求（2026-10-24 新增，第 7 类事件）
    TOOL_PERMISSION = "tool_permission_request"


# ---------------------------------------------------------------------------
# 心跳控制帧（非 6 个业务事件）
# ---------------------------------------------------------------------------
# contracts/ws/events.md §2 规定「心跳：30 秒，服务端发送 ping，客户端需回复 pong」，
# 但 §4 的 6 个业务事件不包含心跳。故心跳作为独立的运维控制帧，
# 使用同一信封格式但不进入业务事件总表。


class WsControlType(str, Enum):
    """连接层控制帧类型（心跳 / 退出提示）。"""

    PING = "ping"
    PONG = "pong"


# ---------------------------------------------------------------------------
# 时间戳 helper
# ---------------------------------------------------------------------------


def utc_now_iso8601_ms() -> str:
    """返回契约要求的 ISO 8601 时间串：``yyyy-MM-ddTHH:mm:ss.SSSZ``（UTC）。

    contracts/ws/events.md §3 规定 timestamp 形如 ``2026-09-13T10:30:00.000Z``。
    """
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


# ---------------------------------------------------------------------------
# 各事件 data 模型（字段逐字对齐 contracts/ws/events.md §5）
# ---------------------------------------------------------------------------

_STRICT = ConfigDict(extra="forbid")


class PlanStep(BaseModel):
    """plan_review.steps[] 单项 —— contracts/ws/events.md §5.5。"""

    model_config = _STRICT

    order: int = Field(description="步骤序号（从 1 开始）")
    description: str = Field(description="步骤描述")
    tool: str = Field(description="该步骤使用的工具名")


class AgentStatusData(BaseModel):
    """``agent_status`` 事件 data —— contracts/ws/events.md §5.1。"""

    model_config = _STRICT

    agent_id: int = Field(description="Agent ID")
    agent_name: str = Field(description="Agent 名称")
    status: AgentStatus = Field(description="状态枚举 idle/running/waiting_input/error/done")
    task_id: Optional[int] = Field(default=None, description="当前任务 ID（idle 时为 null）")
    message: str = Field(description="状态描述信息（显示在 UI 上）")


class StepTagData(BaseModel):
    """``task_progress.tags[]`` 单项 —— contracts/ws/events.md §5.2（P2.7）。"""

    model_config = _STRICT

    icon: str = Field(description="前缀图标编码（ts/react/web 等）")
    label: str = Field(description="标签文本")
    color: Optional[str] = Field(default=None, description="可选自定义颜色")


class TaskProgressData(BaseModel):
    """``task_progress`` 事件 data —— contracts/ws/events.md §5.2。"""

    model_config = _STRICT

    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="执行 Agent ID")
    step_order: int = Field(description="当前步骤序号")
    total_steps: int = Field(description="总步骤数")
    progress: int = Field(ge=0, le=100, description="进度百分比，0-100")
    step_description: str = Field(description="当前步骤描述")
    tool_used: str = Field(description="使用的工具名")
    step_type: Optional[str] = Field(default=None, description="步骤类型（P2.7；缺省 action）")
    parent_step_id: Optional[int] = Field(default=None, description="父步骤 ID（分层/嵌套；P2.7）")
    tags: Optional[list[StepTagData]] = Field(default=None, description="步骤标签（文件/来源；P2.7）")


class ConversationMessageData(BaseModel):
    """``conversation_message`` 事件 data —— contracts/ws/events.md §5.3。

    P4.5（2026-11-03）起 ``session_id`` 必填：前端按它过滤当前聊天与侧栏刷新。
    """

    model_config = _STRICT

    session_id: str = Field(description="会话 ID（P4.5）；前端按它过滤当前聊天与侧栏刷新")
    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    role: MessageRole = Field(description="消息角色 user/assistant/tool")
    content: str = Field(description="消息正文")
    metadata: Optional[dict[str, Any]] = Field(
        default=None,
        description="附加元数据，可选；示例含 tool_name、latency_ms",
    )


class NotificationData(BaseModel):
    """``notification`` 事件 data —— contracts/ws/events.md §5.4。"""

    model_config = _STRICT

    notification_type: str = Field(description="通知类型，如 agent_error、task_done")
    agent_id: int = Field(description="关联 Agent ID")
    agent_name: str = Field(description="关联 Agent 名称")
    title: str = Field(description="通知标题")
    content: str = Field(description="通知正文")
    priority: NotificationPriority = Field(description="优先级 high/normal/low")


class PlanReviewData(BaseModel):
    """``plan_review`` 事件 data —— contracts/ws/events.md §5.5。"""

    model_config = _STRICT

    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    steps: list[PlanStep] = Field(description="计划步骤数组")


class ToolPermissionData(BaseModel):
    """``tool_permission_request`` 事件 data（操作许可）。

    前端据此弹出确认面板：显示命令原文、工作目录、风险级别，
    用户选择「允许一次 / 本任务内允许 / 拒绝」。
    """

    model_config = _STRICT

    request_id: str = Field(description="本次许可请求 ID（回执时原样带回）")
    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    tool: str = Field(description="待执行的工具代码（shell_exec / code_exec）")
    args: dict[str, Any] = Field(default_factory=dict, description="工具入参（命令原文等）")
    workspace_path: str = Field(default="", description="当前工作区")
    risk: str = Field(default="exec", description="风险级别：exec / write / network")
    expires_in: int = Field(default=120, description="等待秒数，超时按拒绝处理")
    reason: str = Field(default="", description="为什么要这个权限（给用户看的说明）")
    # ---- V2-A1（additive）：审批与参数/策略绑定 + 断线补拉所需字段 ----
    # 旧字段一律保留；以下字段缺失时前端回退旧行为（expires_in 倒计时）。
    run_id: Optional[str] = Field(default=None, description="运行 ID（task_runs.run_id；V2-A1）")
    args_hash: Optional[str] = Field(
        default=None, description="规范化工具参数 SHA-256（键排序/UTF-8；V2-A1）"
    )
    policy_version: Optional[str] = Field(
        default=None, description="Mandate 策略版本（审批绑定的依据；V2-A1）"
    )
    step_order: Optional[int] = Field(
        default=None, description="对应任务步骤序号（有则前端工具卡可映射）；V2-A1"
    )
    tool_call_id: Optional[str] = Field(
        default=None, description="LLM tool_call_id（有则前端工具卡可映射）；V2-A1"
    )
    expires_at: Optional[str] = Field(
        default=None,
        description="过期时间 ISO 8601（UTC，yyyy-MM-ddTHH:mm:ss.SSSZ；V2-A1）",
    )


class TtsRequestData(BaseModel):
    """``tts_request`` 事件 data —— contracts/ws/events.md §5.6。

    字段：``agent_id`` + ``text`` + ``session_id``（2026-10-05 冻结的三字段最小集）
    + ``scene``（P4.5/T44-R1 追加，四值枚举）。
    ``session_id`` 自 P4.5 起使用真实会话 ID，不再随机生成；
    ``scene`` 供前端按 ``user_settings.tts_scenes[scene]`` 过滤，缺省不阻断。
    后续若需扩展，在契约 §5.6 表内追加字段，再同步本模型与 ``build_tts_request``。
    """

    model_config = _STRICT

    agent_id: int = Field(description="关联 Agent ID（与 agent_status / notification 同族约定一致）")
    text: str = Field(description="待播报文本（前端收到后调 POST /api/v1/voice/tts 合成并播放）")
    session_id: str = Field(description="播报会话 ID（P4.5 起为真实会话 ID，前端据此关联同一段播报）")
    scene: TtsScene = Field(
        description="播报场景：error / waiting_input / done / status_change；前端按用户设置过滤"
    )


class WsEnvelope(BaseModel):
    """通用消息信封 —— contracts/ws/events.md §3。"""

    type: str = Field(description="事件名（snake_case）")
    timestamp: str = Field(description="ISO 8601，yyyy-MM-ddTHH:mm:ss.SSSZ")
    data: dict[str, Any] = Field(default_factory=dict, description="事件负载")


# ---------------------------------------------------------------------------
# 信封构造 helper（保证字段与时间戳格式统一）
# ---------------------------------------------------------------------------


def _envelope(message_type: str, data: BaseModel) -> dict[str, Any]:
    """把已校验的 data 模型包进统一信封。"""
    return WsEnvelope(
        type=message_type,
        timestamp=utc_now_iso8601_ms(),
        data=data.model_dump(exclude_none=False),
    ).model_dump()


def build_agent_status(
    *,
    agent_id: int,
    agent_name: str,
    status: AgentStatus,
    task_id: Optional[int] = None,
    message: str = "",
) -> dict[str, Any]:
    """构造 ``agent_status`` 消息（contracts/ws/events.md §5.1）。"""
    return _envelope(
        WsMessageType.AGENT_STATUS.value,
        AgentStatusData(
            agent_id=agent_id,
            agent_name=agent_name,
            status=status,
            task_id=task_id,
            message=message,
        ),
    )


def build_task_progress(
    *,
    task_id: int,
    agent_id: int,
    step_order: int,
    total_steps: int,
    progress: int,
    step_description: str,
    tool_used: str,
    step_type: Optional[str] = None,
    parent_step_id: Optional[int] = None,
    tags: Optional[list[StepTagData]] = None,
) -> dict[str, Any]:
    """构造 ``task_progress`` 消息（contracts/ws/events.md §5.2）。"""
    return _envelope(
        WsMessageType.TASK_PROGRESS.value,
        TaskProgressData(
            task_id=task_id,
            agent_id=agent_id,
            step_order=step_order,
            total_steps=total_steps,
            progress=progress,
            step_description=step_description,
            tool_used=tool_used,
            step_type=step_type,
            parent_step_id=parent_step_id,
            tags=tags,
        ),
    )


def build_conversation_message(
    *,
    session_id: str,
    task_id: int,
    agent_id: int,
    role: MessageRole,
    content: str,
    metadata: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """构造 ``conversation_message`` 消息（contracts/ws/events.md §5.3）。"""
    return _envelope(
        WsMessageType.CONVERSATION_MESSAGE.value,
        ConversationMessageData(
            session_id=session_id,
            task_id=task_id,
            agent_id=agent_id,
            role=role,
            content=content,
            metadata=metadata,
        ),
    )


def build_notification(
    *,
    notification_type: str,
    agent_id: int,
    agent_name: str,
    title: str,
    content: str,
    priority: NotificationPriority = "normal",
) -> dict[str, Any]:
    """构造 ``notification`` 消息（contracts/ws/events.md §5.4）。"""
    return _envelope(
        WsMessageType.NOTIFICATION.value,
        NotificationData(
            notification_type=notification_type,
            agent_id=agent_id,
            agent_name=agent_name,
            title=title,
            content=content,
            priority=priority,
        ),
    )


def build_plan_review(
    *,
    task_id: int,
    agent_id: int,
    steps: list[PlanStep | dict[str, Any]],
) -> dict[str, Any]:
    """构造 ``plan_review`` 消息（contracts/ws/events.md §5.5）。"""
    normalized = [s if isinstance(s, PlanStep) else PlanStep(**s) for s in steps]
    return _envelope(
        WsMessageType.PLAN_REVIEW.value,
        PlanReviewData(task_id=task_id, agent_id=agent_id, steps=normalized),
    )


def build_tool_permission_request(
    *,
    request_id: str,
    task_id: int,
    agent_id: int,
    tool: str,
    args: dict[str, Any],
    workspace_path: str = "",
    risk: str = "exec",
    expires_in: int = 120,
    reason: str = "",
    run_id: Optional[str] = None,
    args_hash: Optional[str] = None,
    policy_version: Optional[str] = None,
    step_order: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    expires_at: Optional[str] = None,
) -> dict[str, Any]:
    """构造 ``tool_permission_request`` 消息（操作许可）。

    V2-A1：新增字段全部 **可选且 additive**（run_id/args_hash/policy_version/
    step_order/tool_call_id/expires_at），旧调用方不传时事件结构与旧版一致。
    """
    return _envelope(
        WsMessageType.TOOL_PERMISSION.value,
        ToolPermissionData(
            request_id=request_id,
            task_id=task_id,
            agent_id=agent_id,
            tool=tool,
            args=args,
            workspace_path=workspace_path,
            risk=risk,
            expires_in=expires_in,
            reason=reason,
            run_id=run_id,
            args_hash=args_hash,
            policy_version=policy_version,
            step_order=step_order,
            tool_call_id=tool_call_id,
            expires_at=expires_at,
        ),
    )


def build_tts_request(
    *,
    agent_id: int,
    text: str,
    session_id: str,
    scene: TtsScene,
) -> dict[str, Any]:
    """构造 ``tts_request`` 消息（contracts/ws/events.md §5.6）。"""
    return _envelope(
        WsMessageType.TTS_REQUEST.value,
        TtsRequestData(agent_id=agent_id, text=text, session_id=session_id, scene=scene),
    )


def build_ping() -> dict[str, Any]:
    """构造心跳 ping 控制帧（服务端 → 客户端，30s 一次）。

    携带 ``interval_seconds`` 便于客户端自检，不进入业务事件总表。
    """
    return {
        "type": WsControlType.PING.value,
        "timestamp": utc_now_iso8601_ms(),
        "data": {"interval_seconds": HEARTBEAT_INTERVAL_SECONDS},
    }


__all__ = [
    "AGENT_STATUS_VALUES",
    "AgentStatus",
    "AgentStatusData",
    "ConversationMessageData",
    "HEARTBEAT_INTERVAL_SECONDS",
    "MessageRole",
    "NotificationData",
    "NotificationPriority",
    "PlanReviewData",
    "PlanStep",
    "RECONNECT_BACKOFF_MS",
    "RECONNECT_MAX_RETRIES",
    "StepTagData",
    "TaskProgressData",
    "TtsRequestData",
    "WsControlType",
    "WsEnvelope",
    "WsMessageType",
    "build_agent_status",
    "build_conversation_message",
    "build_notification",
    "build_ping",
    "build_plan_review",
    "build_task_progress",
    "build_tts_request",
    "utc_now_iso8601_ms",
]