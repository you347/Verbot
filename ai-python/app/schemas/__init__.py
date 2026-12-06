"""schemas 包：所有对外/对内数据结构的唯一映射层。

子模块
------
- ``common``     统一响应体（code/message/data）与通用异常、冻结错误码
- ``internal``   Java → Python 内部接口（python-internal.yaml）请求模型
- ``callback``   Python → Java 回调（java-api.yaml tag: callback）请求模型
- ``ws_events``  WebSocket 6 个事件（contracts/ws/events.md）字段模型与构造 helper

约定：所有 JSON 字段一律 snake_case（doc/架构决策记录.md §7 命名规范，D5）。
"""

from app.schemas.callback import (
    CallbackConversationRequest,
    CallbackMemoryRequest,
    CallbackNotificationRequest,
    CallbackOutputRequest,
)
from app.schemas.common import (
    ApiError,
    ErrorCode,
    InternalResponse,
    NotImplementedYetError,
    PHASE_GATE_MESSAGE,
    fail,
    ok,
)
from app.schemas.internal import (
    AgentConfig,
    ToolRef,
    SkillRef,
    TaskExecuteRequest,
    TaskInputRequest,
)
from app.schemas.voice import (
    VoiceAsrRequest,
    VoiceAsrResponse,
    VoiceTtsRequest,
    VoiceTtsResponse,
)
from app.schemas.ws_events import (
    HEARTBEAT_INTERVAL_SECONDS,
    RECONNECT_BACKOFF_MS,
    RECONNECT_MAX_RETRIES,
    AgentStatusData,
    ConversationMessageData,
    NotificationData,
    PlanReviewData,
    PlanStep,
    TaskProgressData,
    TtsRequestData,
    WsEnvelope,
    WsMessageType,
    build_agent_status,
    build_conversation_message,
    build_notification,
    build_ping,
    build_plan_review,
    build_task_progress,
    build_tts_request,
    utc_now_iso8601_ms,
)

__all__ = [
    "AgentConfig",
    "AgentStatusData",
    "ApiError",
    "CallbackConversationRequest",
    "CallbackMemoryRequest",
    "CallbackNotificationRequest",
    "CallbackOutputRequest",
    "ConversationMessageData",
    "ErrorCode",
    "HEARTBEAT_INTERVAL_SECONDS",
    "InternalResponse",
    "NotificationData",
    "NotImplementedYetError",
    "PHASE_GATE_MESSAGE",
    "PlanReviewData",
    "PlanStep",
    "RECONNECT_BACKOFF_MS",
    "RECONNECT_MAX_RETRIES",
    "ToolRef",
    "SkillRef",
    "TaskExecuteRequest",
    "TaskInputRequest",
    "TaskProgressData",
    "TtsRequestData",
    "WsEnvelope",
    "WsMessageType",
    "VoiceAsrRequest",
    "VoiceAsrResponse",
    "VoiceTtsRequest",
    "VoiceTtsResponse",
    "build_agent_status",
    "build_conversation_message",
    "build_notification",
    "build_ping",
    "build_plan_review",
    "build_task_progress",
    "build_tts_request",
    "fail",
    "ok",
    "utc_now_iso8601_ms",
]