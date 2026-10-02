"""本文件用途
------------
语音识别（ASR）服务封装。

依据契约
--------
- ``doc/架构决策记录.md`` D18（云端 ASR ``qwen-audio-3.1-asr-flash-streaming``，
  **DashScope 原生 WebSocket 实时流式**，不能用 OpenAI 兼容客户端）、
  D40（本地通道改 SenseVoice-Small 独立服务，取代原 faster-whisper）、
  D20（``ASR_FALLBACK_ENABLED`` 默认关闭）。
- ``ai-python/.env.example``：ASR_* 全部配置项（端点、模型、语种、ITN、热词、上下文、兜底）。
- ``ai-python/app/core/config.py``（已存在，禁止改写）：配置读取入口 ``settings``。
- ``contracts/mqtt/topics.md`` §3.1：音频块格式 ``pcm_16bit_16khz_mono``（P5 硬件侧约定，可作参考）。

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用。

实现状态（诚实标注）
--------------------
TODO(P1)：本文件当前**只有骨架**。真实实现需要：
  1. 用 dashscope SDK 的实时语音识别协议（``wss://.../api-ws/v1/inference``）建立 WebSocket 会话，
     上行音频帧、下行增量识别结果（边说边出字）；
  2. 断网时切换到 faster-whisper 本地识别；
  3. 把热词（``settings.asr_hot_word_list``）与上下文 Prompt 注入识别参数。
在 P1 完成前，``transcribe`` 抛出 ``NotImplementedYetError``，不返回伪造文本。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import NotImplementedYetError
from app.schemas.voice import VoiceAsrRequest, VoiceAsrResponse

logger = logging.getLogger(__name__)

#: 实现阶段标签，便于日志与验收统一检索
_PHASE_TODO = "TODO(P1)：ASR 实时流式识别尚未实现"


@dataclass
class AsrResult:
    """ASR 领域结果（与传输层解耦）。"""

    text: str
    provider: str
    is_fallback: bool = False
    session_id: Optional[str] = None
    raw_events: list[dict[str, Any]] = field(default_factory=list)


def asr_config_snapshot() -> dict[str, Any]:
    """导出 ASR 相关配置快照（不含任何密钥），用于日志与自检。"""
    return {
        "provider": settings.asr_provider,
        "streaming_url": settings.asr_streaming_url,
        "model": settings.asr_model,
        "language": settings.asr_language,
        "enable_itn": settings.asr_enable_itn,
        "hot_word_count": len(settings.asr_hot_word_list),
        "has_context_prompt": bool(settings.asr_context_prompt),
        "fallback_enabled": settings.asr_fallback_enabled,
        "fallback_model_size": settings.asr_fallback_model_size,
        "fallback_device": settings.asr_fallback_device,
    }


class StreamingAsrSession:
    """dashscope 实时流式识别会话（骨架）。

    生命周期：``open()`` → 多次 ``push_audio_chunk()`` → ``finish()``。
    端点与鉴权模型参考 ``settings.asr_streaming_url`` 与百炼 DashScope 实时语音协议。

    TODO(P1)：补齐与 dashscope WebSocket 的握手、鉴权、音频帧封装与结果增量回调。
    """

    def __init__(self, *, language: Optional[str] = None, session_id: Optional[str] = None) -> None:
        self.language = language if language is not None else (settings.asr_language or None)
        self.session_id = session_id
        self._closed = False

    async def open(self) -> None:
        """建立与 dashscope 的实时识别 WebSocket 会话。"""
        raise NotImplementedYetError(_PHASE_TODO)

    async def push_audio_chunk(self, chunk: bytes) -> Optional[str]:
        """上行一块音频，返回当前已确认的增量文本（若有）。"""
        raise NotImplementedYetError(_PHASE_TODO)

    async def finish(self) -> AsrResult:
        """结束上行并返回最终识别结果。"""
        raise NotImplementedYetError(_PHASE_TODO)

    async def close(self) -> None:
        """关闭会话（幂等）。"""
        self._closed = True


async def _transcribe_via_dashscope(payload: VoiceAsrRequest) -> AsrResult:
    """云端主通道：dashscope 实时流式识别。

    TODO(P1)：实现要点
      1. 必须使用 ``dashscope`` SDK 的实时语音识别接口，**不得**改用 OpenAI 兼容客户端；
      2. 支持热词与上下文 Prompt 注入（``settings.asr_hot_word_list`` / ``asr_context_prompt``）；
      3. ``settings.asr_enable_itn`` 控制逆文本标准化。
    """
    raise NotImplementedYetError(_PHASE_TODO)


async def _transcribe_local_fallback(payload: VoiceAsrRequest) -> AsrResult:
    """断网兜底：faster-whisper 本地识别。

    仅在 ``settings.asr_fallback_enabled`` 为真且云端不可达时启用。

    TODO(P1)：加载 ``settings.asr_fallback_model_size`` 指定模型，
              设备由 ``settings.asr_fallback_device``（cpu/cuda）决定；
              模型需常驻缓存以避免每次调用重复加载。
    """
    raise NotImplementedYetError("TODO(P1)：ASR 本地兜底（faster-whisper）尚未实现")


async def transcribe(payload: VoiceAsrRequest) -> VoiceAsrResponse:
    """语音识别入口：一次完整录音 → 文本。

    Args:
        payload: 来自 ``POST /api/v1/voice/asr`` 的请求体。

    Returns:
        VoiceAsrResponse: 识别文本与使用的通道。

    Raises:
        NotImplementedYetError: P1 之前恒抛出（骨架阶段）。
    """
    logger.info("ASR 请求：provider=%s", settings.asr_provider)
    if settings.asr_provider == "local":
        result = await _transcribe_local_fallback(payload)
    else:
        result = await _transcribe_via_dashscope(payload)
    return VoiceAsrResponse(
        text=result.text,
        session_id=result.session_id or payload.session_id,
        provider=result.provider,
        is_fallback=result.is_fallback,
    )


__all__ = [
    "AsrResult",
    "StreamingAsrSession",
    "asr_config_snapshot",
    "transcribe",
]