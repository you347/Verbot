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
4. **V2-A3（additive）**：信封在 ``type/timestamp/data`` 之外追加
   ``event_id / seq / stream_id / run_id / task_id``（均可选，旧消费者忽略）。
   ``seq`` 为**进程内**按 ``stream_id`` 单调递增的序号（加锁），进程重启可重置；
   前端只用它发现「当前连接内」的重复/乱序/缺口，不得跨进程比较。
   旧字段语义与 data 模型均未改动；``build_ping`` 等控制帧不加这些字段。
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 契约常量
# ---------------------------------------------------------------------------

#: 心跳间隔（秒）—— contracts/ws/events.md §2
HEARTBEAT_INTERVAL_SECONDS = 30

#: 断线重连指数退避序列（毫秒）—— contracts/ws/events.md §6（前端使用）
RECONNECT_BACKOFF_MS: tuple[int, ...] = (1000, 2000, 4000, 8000, 16000, 30000)

#: 最大重连次数 —— contracts/ws/events.md §6
RECONNECT_MAX_RETRIES = 10

#: V2-A3：无 task/session 归属时的兜底流；发送给具体用户时由 ws 层改写为 ``user:{user_id}``
GLOBAL_STREAM_ID = "global"

#: V2-A3：event_id 前缀（与 Java canonical ``evt-<32hex>`` 同形，便于日志关联）
EVENT_ID_PREFIX = "evt-"

#: Agent 运行时状态枚举 —— contracts/ws/events.md §5.1
AGENT_STATUS_VALUES = ("idle", "running", "waiting_input", "error", "done")

AgentStatus = Literal["idle", "running", "waiting_input", "error", "done"]
MessageRole = Literal["user", "assistant", "system", "tool"]
NotificationPriority = Literal["high", "normal", "low"]

#: TTS 播报场景枚举 —— contracts/ws/events.md §5.6（P4.5/T44-R1）
TTS_SCENE_VALUES = ("error", "waiting_input", "done", "status_change")
TtsScene = Literal["error", "waiting_input", "done", "status_change"]

#: Harness Job 状态词表 —— contracts/ws/events.md §5.12 / R-Batch3A §3.1。
JOB_STATE_VALUES = (
    "queued",
    "running",
    "cancel_requested",
    "succeeded",
    "failed",
    "timed_out",
    "cancelled",
    "cancel_failed",
    "unknown",
)
JobState = Literal[
    "queued",
    "running",
    "cancel_requested",
    "succeeded",
    "failed",
    "timed_out",
    "cancelled",
    "cancel_failed",
    "unknown",
]

#: Job 输出流枚举 —— contracts/ws/events.md §5.13（两条流独立游标）。
JOB_OUTPUT_STREAMS = ("stdout", "stderr")
JobOutputStream = Literal["stdout", "stderr"]


class WsMessageType(str, Enum):
    """``type`` 字段的取值（contracts/ws/events.md §4）。"""

    AGENT_STATUS = "agent_status"
    TASK_PROGRESS = "task_progress"
    CONVERSATION_MESSAGE = "conversation_message"
    NOTIFICATION = "notification"
    PLAN_REVIEW = "plan_review"
    TTS_REQUEST = "tts_request"
    #: 高风险工具执行前的许可请求（2026-10-24 新增，第 7 类事件）
    TOOL_PERMISSION = "tool_permission_request"
    #: R-02：计划在挂起确认期间被编辑/重规划（第 13 类事件，§5.11）
    PLAN_UPDATED = "plan_updated"
    #: H3A-C / H3A-P2：后台 Harness Job 状态变更（第 14 类事件，§5.12）
    JOB_STATUS = "job_status"
    #: H3A-C / H3A-P2：Job 有新字节可读（仅提示，§5.13）
    JOB_OUTPUT_AVAILABLE = "job_output_available"
    #: 契约预留（§5.14）：3A **不发送**，3B 接线；此处仅登记事件名。
    TASK_STATUS = "task_status"
    #: LLM 流式输出增量（additive）：前端按 message_id 拼接，done=True 收敛。
    ASSISTANT_DELTA = "assistant_delta"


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


class AssistantDeltaData(BaseModel):
    """``assistant_delta`` 事件 data —— LLM 流式增量（additive）。

    ``message_id`` 标识一次回复的流；``delta`` 为本帧新增文本；``done=True``
    表示该流结束（正常收敛或被动中止）；``discard=True`` 表示该流是工具调用轮
    的中间文本，前端应丢弃对应临时消息（最终回复仍由 ``conversation_message`` 落定）。
    """

    model_config = _STRICT

    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    session_id: str = Field(description="会话 ID")
    message_id: str = Field(description="流式消息标识（同一次回复内稳定）")
    delta: str = Field(default="", description="本帧新增文本（done 可为空）")
    done: bool = Field(default=False, description="是否结束")
    discard: bool = Field(default=False, description="是否丢弃该临时消息（工具调用中间轮）")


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
    # R-02 additive（可选）：旧 Python 不发时保持 None，前端按无 hash 的旧计划处理。
    plan_hash: Optional[str] = Field(
        default=None, description="计划规范化 SHA-256（小写 hex；R-02 additive）"
    )
    plan_version: Optional[int] = Field(
        default=None, description="计划版本（每次生成/编辑 +1；R-02 additive）"
    )
    # 2026-12-13：Plan 模式改为只读计划，不再等待确认；前端据此隐藏确认/修改按钮。
    readonly: bool = Field(
        default=False, description="只读计划（Plan 模式）：展示用，不可确认/修改"
    )


class PlanUpdatedData(BaseModel):
    """``plan_updated`` 事件 data —— contracts/ws/events.md §5.11（R-02 新增）。"""

    model_config = _STRICT

    task_id: int = Field(description="任务 ID")
    agent_id: int = Field(description="Agent ID")
    steps: list[PlanStep] = Field(description="更新后的完整计划")
    plan_hash: Optional[str] = Field(
        default=None, description="更新后的计划 SHA-256（小写 hex）"
    )
    plan_version: Optional[int] = Field(
        default=None, description="更新后的计划版本（与 hash 同源变化）"
    )
    instruction: Optional[str] = Field(
        default=None, description="触发本次更新的用户意见（编辑/重规划说明）"
    )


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


class JobStatusData(BaseModel):
    """``job_status`` 事件 data —— contracts/ws/events.md §5.12。

    **字段边界（硬约束）**：只含短元数据；不得携带 stdout/stderr 正文、命令原文、
    宿主/spool 路径、容器名、``worker_id`` / ``fencing_token`` / ``lease_expires_at``。
    """

    model_config = _STRICT

    job_id: str = Field(description="Job ID（UUID，36 字符）")
    task_id: int = Field(description="归属任务 ID")
    state: JobState = Field(description="Job 状态（与 harness_jobs.state 同词表）")
    exit_code: Optional[int] = Field(default=None, description="进程退出码（取不到为 null）")
    error_code: Optional[str] = Field(default=None, description="失败分类码（≤64）")
    stdout_bytes: int = Field(default=0, ge=0, description="已落盘 stdout 字节数（非正文）")
    stderr_bytes: int = Field(default=0, ge=0, description="已落盘 stderr 字节数（非正文）")
    # H2-03 / L3（additive）：重试链短元数据。首跑为 retry_of_job_id=null + retry_depth=0，
    # 前端据此直接画「原 Job → 重试 Job」，不必等 HTTP 刷新补齐（旧客户端忽略这两字段）。
    retry_of_job_id: Optional[str] = Field(
        default=None, description="本 Job 由哪个人工重试 Job 派生（首跑为 null）"
    )
    retry_depth: int = Field(
        default=0, ge=0, le=3, description="人工重试层数（0=首跑，契约上限 3）"
    )


class JobOutputAvailableData(BaseModel):
    """``job_output_available`` 事件 data —— contracts/ws/events.md §5.13。

    只是「有新字节」的提示，不携带正文；HTTP 输出游标 API 才是读取/恢复真源。
    """

    model_config = _STRICT

    job_id: str = Field(description="Job ID（UUID）")
    stream: JobOutputStream = Field(description="输出流：stdout / stderr（独立游标）")
    offset: int = Field(ge=0, description="本批新增字节的起始偏移（写入前位置）")
    length: int = Field(gt=0, description="本批新增字节数（>0，不携带内容）")
    seq: int = Field(ge=1, description="同一 job_id+stream 的进程内单调序号（1,2,3…）")
    final: bool = Field(default=False, description="true = 该流已收口，之后不会再有新字节")


class WsEnvelope(BaseModel):
    """通用消息信封 —— contracts/ws/events.md §3（V2-A3 additive 扩展）。

    前三个字段是契约冻结的旧字段，语义/格式不变；后五个是 V2-A3 追加的可选
    可判漏字段（旧服务端不发送时前端按旧消息处理）：
    - ``event_id``：每次发送唯一（``evt-<32hex>``），用于前端幂等去重；
    - ``seq``：进程内按 ``stream_id`` 单调递增，进程重启可重置；
    - ``stream_id``：``task:{id}`` / ``session:{id}`` / ``user:{id}`` / ``global``；
    - ``run_id`` / ``task_id``：从 data 提取，缺失为 null（不伪造）。
    """

    type: str = Field(description="事件名（snake_case）")
    timestamp: str = Field(description="ISO 8601，yyyy-MM-ddTHH:mm:ss.SSSZ")
    data: dict[str, Any] = Field(default_factory=dict, description="事件负载")
    # ---- V2-A3（additive）：信封可判漏字段 ----
    event_id: Optional[str] = Field(default=None, description="发送侧唯一事件 ID（evt-<32hex>）")
    seq: Optional[int] = Field(
        default=None, description="进程内按 stream_id 单调递增的序号（重启可重置）"
    )
    stream_id: Optional[str] = Field(
        default=None, description="事件流：task:{id} / session:{id} / user:{id} / global"
    )
    run_id: Optional[str] = Field(default=None, description="运行 ID（从 data 提取；缺失 null）")
    task_id: Optional[int] = Field(default=None, description="任务 ID（从 data 提取；缺失 null）")


# ---------------------------------------------------------------------------
# V2-A3：进程内流序号（stream_id → 单调递增 int）
# ---------------------------------------------------------------------------


class StreamSequencer:
    """进程内 WS 事件流序号分配器。

    - 按 ``stream_id`` 独立计数，从 1 开始单调递增；
    - ``threading.Lock`` 保证多线程并发发送时不重号（同一 stream 的 seq 并发安全）；
    - **进程重启后清零**：seq 只表示「当前进程内该流的发送顺序」，前端不得跨进程比较，
      只用于在**当前连接内**发现重复/乱序/缺口。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, int] = {}

    def next(self, stream_id: str) -> int:
        """分配下一个序号（同流从 1 开始，1,2,3,...）。"""
        with self._lock:
            value = self._last.get(stream_id, 0) + 1
            self._last[stream_id] = value
            return value

    def last(self, stream_id: str) -> int:
        """查看某流已分配到的最大序号（未分配为 0）。"""
        with self._lock:
            return self._last.get(stream_id, 0)

    def reset(self) -> None:
        """清空全部计数（仅供测试模拟进程重启；生产不在运行时调用）。"""
        with self._lock:
            self._last.clear()


#: 进程内单例序号分配器（ws 层与 ``_envelope`` 共用）
_STREAM_SEQUENCER = StreamSequencer()


def next_stream_seq(stream_id: str) -> int:
    """为指定流分配下一个进程内序号。"""
    return _STREAM_SEQUENCER.next(stream_id)


def reset_stream_sequencer() -> None:
    """清空进程内序号（测试专用；生产运行时不调用）。"""
    _STREAM_SEQUENCER.reset()


def build_event_id() -> str:
    """生成发送侧唯一事件 ID：``evt-<32hex>``（uuid4，碰撞概率可忽略）。"""
    return f"{EVENT_ID_PREFIX}{uuid.uuid4().hex}"


def _coerce_task_id(value: Any) -> Optional[int]:
    """把 data 中的 task_id 收敛为正整数；缺失/非法返回 None（不伪造）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _coerce_run_id(value: Any) -> Optional[str]:
    """把 data 中的 run_id 收敛为非空字符串；缺失/非法返回 None（不伪造）。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def stream_id_for_data(data: dict[str, Any]) -> str:
    """按 data 推导事件流：优先 ``task:{task_id}``，其次 ``session:{session_id}``，否则 ``global``。

    ``global`` 是进程级兜底流；``ConnectionManager`` 在发给具体用户时会改写为
    ``user:{user_id}``（见 ``stamp_user_stream``），避免不同用户的全局事件共享一个 seq 流。
    """
    task_id = _coerce_task_id(data.get("task_id"))
    if task_id is not None:
        return f"task:{task_id}"
    session_id = data.get("session_id")
    if isinstance(session_id, str) and session_id.strip():
        return f"session:{session_id.strip()}"
    return GLOBAL_STREAM_ID


def stamp_user_stream(envelope: dict[str, Any], user_id: int) -> dict[str, Any]:
    """把兜底 ``global`` 流的信封改写为 ``user:{user_id}`` 流并重新分配 seq。

    V2-A3：agent_status(idle)/notification 等无 task/session 归属的事件由
    ``ConnectionManager`` 按用户投递；若仍共享进程级 ``global`` 流，不同用户各自
    收到的 seq 会出现「跳号」，前端会误判缺口。此处在**发送前**按用户流重新编号。

    非 ``global`` 流（task/session）原样返回；``user_id`` 非法时原样返回。
    """
    if not isinstance(envelope, dict):
        return envelope
    if envelope.get("stream_id") != GLOBAL_STREAM_ID:
        return envelope
    user_key = _coerce_task_id(user_id)
    if user_key is None:
        return envelope

    stamped = dict(envelope)
    stream_id = f"user:{user_key}"
    stamped["stream_id"] = stream_id
    try:
        stamped["seq"] = next_stream_seq(stream_id)
    except Exception:  # noqa: BLE001 - seq 失败不得阻断发送
        logger.exception("WS 事件用户流 seq 分配失败，降级为不带 seq（stream_id=%s）", stream_id)
        stamped["seq"] = None
    return stamped


# ---------------------------------------------------------------------------
# 信封构造 helper（保证字段与时间戳格式统一）
# ---------------------------------------------------------------------------


def _envelope(message_type: str, data: BaseModel) -> dict[str, Any]:
    """把已校验的 data 模型包进统一信封。

    V2-A3：在旧字段 ``type/timestamp/data`` 之外 additive 注入可判漏字段。
    - ``event_id`` 每次发送唯一；
    - ``stream_id`` 按 data 推导（task > session > global）；
    - ``seq`` 进程内按流单调（加锁）；**分配失败不阻断发送**，降级为 ``seq=null``
      并记录日志（不伪造连续序号）；
    - ``run_id/task_id`` 只从 data 提取，缺失为 null。
    """
    payload = data.model_dump(exclude_none=False)
    stream_id = stream_id_for_data(payload)
    seq: Optional[int] = None
    try:
        seq = next_stream_seq(stream_id)
    except Exception:  # noqa: BLE001 - seq 是增强字段，失败不得阻断业务事件
        logger.exception("WS 事件 seq 分配失败，降级为不带 seq 发送（stream_id=%s）", stream_id)

    return WsEnvelope(
        type=message_type,
        timestamp=utc_now_iso8601_ms(),
        data=payload,
        event_id=build_event_id(),
        seq=seq,
        stream_id=stream_id,
        run_id=_coerce_run_id(payload.get("run_id")),
        task_id=_coerce_task_id(payload.get("task_id")),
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


def build_assistant_delta(
    *,
    task_id: int,
    agent_id: int,
    session_id: str,
    message_id: str,
    delta: str = "",
    done: bool = False,
    discard: bool = False,
) -> dict[str, Any]:
    """构造 ``assistant_delta`` 消息（LLM 流式增量）。"""
    return _envelope(
        WsMessageType.ASSISTANT_DELTA.value,
        AssistantDeltaData(
            task_id=task_id,
            agent_id=agent_id,
            session_id=session_id,
            message_id=message_id,
            delta=delta,
            done=done,
            discard=discard,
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
    plan_hash: Optional[str] = None,
    plan_version: Optional[int] = None,
    readonly: bool = False,
) -> dict[str, Any]:
    """构造 ``plan_review`` 消息（contracts/ws/events.md §5.5）。

    R-02：``plan_hash`` / ``plan_version`` 为 additive 可选字段，旧调用方不传时
    事件结构与旧版一致（值为 null，前端按「无 hash 的旧计划」处理）。
    ``readonly``：Plan 模式的只读计划（无确认动作）。
    """
    normalized = [s if isinstance(s, PlanStep) else PlanStep(**s) for s in steps]
    return _envelope(
        WsMessageType.PLAN_REVIEW.value,
        PlanReviewData(
            task_id=task_id,
            agent_id=agent_id,
            steps=normalized,
            plan_hash=plan_hash,
            plan_version=plan_version,
            readonly=readonly,
        ),
    )


def build_plan_updated(
    *,
    task_id: int,
    agent_id: int,
    steps: list[PlanStep | dict[str, Any]],
    plan_hash: Optional[str] = None,
    plan_version: Optional[int] = None,
    instruction: Optional[str] = None,
) -> dict[str, Any]:
    """构造 ``plan_updated`` 消息（contracts/ws/events.md §5.11，R-02 新增）。"""
    normalized = [s if isinstance(s, PlanStep) else PlanStep(**s) for s in steps]
    return _envelope(
        WsMessageType.PLAN_UPDATED.value,
        PlanUpdatedData(
            task_id=task_id,
            agent_id=agent_id,
            steps=normalized,
            plan_hash=plan_hash,
            plan_version=plan_version,
            instruction=instruction,
        ),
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


def build_job_status(
    *,
    job_id: str,
    task_id: int,
    state: JobState,
    exit_code: Optional[int] = None,
    error_code: Optional[str] = None,
    stdout_bytes: int = 0,
    stderr_bytes: int = 0,
    retry_of_job_id: Optional[str] = None,
    retry_depth: int = 0,
) -> dict[str, Any]:
    """构造 ``job_status`` 消息（contracts/ws/events.md §5.12）。

    只输出短元数据；输出正文/命令/宿主路径/容器名/worker/fencing 一律不出现在事件里。
    H2-03 / L3（additive）：带 ``retry_of_job_id`` / ``retry_depth``，让前端在 WS 事件里
    就能画出重试链，不必等 HTTP 刷新；首跑固定为 ``null`` / ``0``。
    """
    return _envelope(
        WsMessageType.JOB_STATUS.value,
        JobStatusData(
            job_id=job_id,
            task_id=task_id,
            state=state,
            exit_code=exit_code,
            error_code=error_code,
            stdout_bytes=stdout_bytes,
            stderr_bytes=stderr_bytes,
            retry_of_job_id=retry_of_job_id,
            retry_depth=retry_depth,
        ),
    )


def build_job_output_available(
    *,
    job_id: str,
    stream: JobOutputStream,
    offset: int,
    length: int,
    seq: int,
    final: bool = False,
) -> dict[str, Any]:
    """构造 ``job_output_available`` 消息（contracts/ws/events.md §5.13）。

    ``seq`` 是**业务流**序号（同一 ``job_id``+``stream`` 单调），与信封级
    ``seq``（按 stream_id）语义不同；后者由 ``_envelope`` 另行分配。
    """
    return _envelope(
        WsMessageType.JOB_OUTPUT_AVAILABLE.value,
        JobOutputAvailableData(
            job_id=job_id,
            stream=stream,
            offset=offset,
            length=length,
            seq=seq,
            final=final,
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
    "EVENT_ID_PREFIX",
    "GLOBAL_STREAM_ID",
    "HEARTBEAT_INTERVAL_SECONDS",
    "JOB_OUTPUT_STREAMS",
    "JOB_STATE_VALUES",
    "JobOutputAvailableData",
    "JobOutputStream",
    "JobState",
    "JobStatusData",
    "MessageRole",
    "NotificationData",
    "NotificationPriority",
    "PlanReviewData",
    "PlanStep",
    "PlanUpdatedData",
    "RECONNECT_BACKOFF_MS",
    "RECONNECT_MAX_RETRIES",
    "StepTagData",
    "StreamSequencer",
    "TaskProgressData",
    "TtsRequestData",
    "WsControlType",
    "WsEnvelope",
    "WsMessageType",
    "build_agent_status",
    "build_conversation_message",
    "build_event_id",
    "build_job_output_available",
    "build_job_status",
    "build_notification",
    "build_ping",
    "build_plan_review",
    "build_plan_updated",
    "build_task_progress",
    "build_tts_request",
    "next_stream_seq",
    "reset_stream_sequencer",
    "stamp_user_stream",
    "stream_id_for_data",
    "utc_now_iso8601_ms",
]