"""本文件用途
------------
桌面语音助手（Voice 页面）的语音输入/输出入参出参模型。

依据契约
--------
- ``doc/架构决策记录.md``
  - §2 技术栈（D18/D19）：ASR ``qwen-audio-3.1-asr-flash-streaming``（WebSocket 实时流式，走
    dashscope SDK）、TTS ``qwen-audio-3.1-tts-flash`` + 音色 ``longanwen_v3.1``
- ``doc/电子规划/p1/P1落地设计.md`` §三（语音链路，D31/D37）与 §八（Voice.vue 前端）
- ``contracts/mqtt/topics.md`` §3.1 / §3.3（音频块 ``format`` 约定：``pcm_16bit_16khz_mono``）

主要责任模块
------------
``app/routers/voice.py``（路由）与 ``app/services/asr.py`` / ``app/services/tts.py``（实现）。

TODO(P1)：``contracts/openapi/`` 目前未定义语音接口（ASR/TTS）的路径与鉴权通道，
          Java ↔ Python 的数据流（doc/架构决策记录.md §3）也未说明音频如何抵达 Python。
          本组模型为骨架期的最小入参约定，联调前必须与 Java / 前端确认后回填契约，
          并同步修正 ``app/routers/voice.py`` 的路径与鉴权。
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

AudioFormat = Literal["pcm", "mp3", "wav", "opus"]


class VoiceAsrRequest(BaseModel):
    """语音识别入参（按键说话/一次完整录音）。"""

    model_config = ConfigDict(extra="ignore")

    audio_base64: str = Field(description="Base64 编码的音频数据")
    audio_format: AudioFormat = Field(default="pcm", description="音频格式")
    sample_rate: int = Field(default=16000, description="采样率（Hz）")
    language: Optional[str] = Field(
        default=None,
        description="语种；留空表示不指定（中英混说时更准），已知纯中文可填 zh",
    )
    session_id: Optional[str] = Field(default=None, description="语音会话 ID（可选）")


class VoiceAsrResponse(BaseModel):
    """语音识别出参。"""

    model_config = ConfigDict(extra="ignore")

    text: str = Field(description="识别文本")
    session_id: Optional[str] = Field(default=None, description="语音会话 ID")
    provider: str = Field(default="bailian_streaming", description="实际使用的识别通道")
    is_fallback: bool = Field(
        default=False,
        description="是否走了本地断网兜底（faster-whisper，由 ASR_FALLBACK_ENABLED 控制）",
    )


class VoiceTtsRequest(BaseModel):
    """语音合成入参。"""

    model_config = ConfigDict(extra="ignore")

    text: str = Field(description="待播报文本")
    session_id: Optional[str] = Field(default=None, description="播报会话 ID")
    instruction: Optional[str] = Field(
        default=None,
        description="指令控制：用自然语言控制语速与情绪；留空则不启用",
    )


class VoiceTtsResponse(BaseModel):
    """语音合成出参。"""

    model_config = ConfigDict(extra="ignore")

    audio_base64: str = Field(description="Base64 编码的合成音频")
    audio_format: AudioFormat = Field(default="mp3", description="音频格式")
    sample_rate: int = Field(default=24000, description="采样率（Hz）")
    session_id: Optional[str] = Field(default=None, description="播报会话 ID")


class WakeLastResponse(BaseModel):
    """最近一次全局唤醒指令（``verbot:wake:last`` 的存储体）。

    由 ``app/services/wake.py`` 写入；``GET /api/v1/voice/wake/last`` 取走即消费，
    因此同一 ``since`` 重复轮询不会再返回同一条。
    """

    model_config = ConfigDict(extra="ignore")

    text: str = Field(description="唤醒后收到的指令文本（已剪掉唤醒词）")
    matched: str = Field(
        default="wake",
        description="唤醒来源标记（publish_utterance 写入，当前固定为 wake）",
    )
    at: int = Field(default=0, description="写入时间（Unix 秒），也是 since 的比较基准")


class WakeQueueItem(BaseModel):
    """唤醒指令队列条目（与 ``WakeController`` 写入 Redis 的条目一致）。

    ``state`` 取值：``pending``（待消费）/ ``claimed``（前端已认领）/
    ``prefilled``（已预填输入框）/ ``executed``（已建任务）/ ``fallback``（已交 Java 兜底）。
    """

    model_config = ConfigDict(extra="ignore")

    request_id: str = Field(description="指令唯一 ID（跨前端/Java 幂等键）")
    text: str = Field(description="指令文本（已剪掉唤醒词且非空）")
    matched: str = Field(default="wake", description="命中的唤醒方式")
    at: float = Field(default=0.0, description="产生时间（epoch 秒，含小数）")
    user_id: int = Field(default=0, description="归属用户 ID")
    state: str = Field(default="pending", description="消费状态")
    task_id: Optional[int] = Field(default=None, description="已建任务 ID（如有）")


class WakeQueueResponse(BaseModel):
    items: list[WakeQueueItem] = Field(default_factory=list, description="未消费的待办指令")
    server_time: float = Field(default=0.0, description="服务端当前时间（epoch 秒）")


class WakePresenceRequest(BaseModel):
    """前端心跳：上报当前是否在线消费唤醒指令，以及兜底建任务上下文。"""

    listening: bool = Field(default=False, description="语音唤醒消费开关是否开启")
    visible: bool = Field(default=True, description="页面当前是否可见（非隐藏标签页/最小化）")
    voice_page_open: bool = Field(default=False, description="当前是否位于 /voice 语音页")
    wake_autosubmit: bool = Field(default=False, description="唤醒后是否自动提交执行")
    busy: bool = Field(default=False, description="是否正在按压说话/识别中（忙时不投递给前端，交 Java 兜底）")
    active_agent_id: Optional[int] = Field(default=None, gt=0, description="当前可用 Agent ID（供离线兜底复用）")
    workspace_path: Optional[str] = Field(default=None, description="当前工作区路径（供离线兜底复用）")
    wake_enabled: Optional[bool] = Field(default=None, description="同步守护常听 Redis 开关（传了才写）")


class WakePresenceResponse(BaseModel):
    ok: bool = True
    server_time: float = 0.0
    presence_ttl_s: float = 12.0


class WakeClaimRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128, description="待认领的指令 request_id")


class WakeClaimResponse(BaseModel):
    claimed: bool = Field(description="是否认领成功；False 表示已被兜底或其他客户端处理")
    state: str = Field(default="pending")
    task_id: Optional[int] = Field(default=None)


class WakeAckRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    ok: bool = Field(default=True, description="前端处理是否成功；False 会释放认领并触发兜底")
    task_id: Optional[int] = Field(default=None, description="前端建好的任务 ID（成功时回填）")
    state: Optional[str] = Field(default=None, description="显式目标状态（如 prefilled）")


class WakeAckResponse(BaseModel):
    ok: bool = True
    state: str = "pending"


class WakeTtsPlayingRequest(BaseModel):
    """前端 TTS 播报状态上报：守护据此在播报期间抑制回声误唤醒。"""

    playing: bool
    text: Optional[str] = Field(default=None, max_length=2000, description="正在播报的文本（用于文本级回声剪除）")
    duration_ms: Optional[int] = Field(default=None, ge=0, le=120000, description="预计播报时长（毫秒）")


class WakeTtsPlayingResponse(BaseModel):
    ok: bool = True


class WakeHealthResponse(BaseModel):
    enabled: bool = False
    state: str = "unknown"
    daemon: dict = Field(default_factory=dict)
    presence: dict = Field(default_factory=dict)
    queue_pending: int = 0
    config: dict = Field(default_factory=dict)
    metrics: dict = Field(default_factory=dict)
    capture: dict = Field(default_factory=dict)


class WakeModeRequest(BaseModel):
    """运行时切换唤醒模式（写 Redis ``verbot:wake:mode``，守护 2 秒内生效，无需改 .env 重启）。"""

    mode: str = Field(description="local_kws / asr_fallback / disabled；空串表示清除覆盖、回到环境变量配置")


class WakeModeResponse(BaseModel):
    ok: bool = True
    mode: str
    override: Optional[str] = None


__all__ = [
    "AudioFormat",
    "VoiceAsrRequest",
    "VoiceAsrResponse",
    "VoiceTtsRequest",
    "VoiceTtsResponse",
    "WakeLastResponse",
    "WakeQueueItem",
    "WakeQueueResponse",
    "WakePresenceRequest",
    "WakePresenceResponse",
    "WakeClaimRequest",
    "WakeClaimResponse",
    "WakeAckRequest",
    "WakeAckResponse",
    "WakeTtsPlayingRequest",
    "WakeTtsPlayingResponse",
    "WakeHealthResponse",
    "WakeModeRequest",
    "WakeModeResponse",
]
