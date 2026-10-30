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


__all__ = [
    "AudioFormat",
    "VoiceAsrRequest",
    "VoiceAsrResponse",
    "VoiceTtsRequest",
    "VoiceTtsResponse",
    "WakeLastResponse",
]