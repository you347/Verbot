"""本文件用途
------------
语音识别（ASR）服务封装。

依据契约
--------
- ``scaffold_spec.md`` §8：ASR 选型 ``qwen-audio-3.1-asr-flash-streaming``，
  **WebSocket 实时流式**，必须走 dashscope SDK（不能用 OpenAI 兼容客户端）；
  本地断网兜底 ``faster-whisper``，由 ``ASR_FALLBACK_ENABLED`` 控制。
- ``ai-python/.env.example``：ASR_* 全部配置项（端点、模型、语种、ITN、热词、上下文、兜底）。
- ``ai-python/app/core/config.py``（已存在，禁止改写）：配置读取入口 ``settings``。
- ``contracts/mqtt/topics.md`` §3.1：音频块格式 ``pcm_16bit_16khz_mono``（P5 硬件侧约定，可作参考）。

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用。

实现说明（P1 第三刀，2026-10-06）
--------------------------------
1. ``transcribe`` 主通道：dashscope ``Recognition`` 类（同步回调 SDK），
   用 ``asyncio.to_thread`` 包装为 async；音频分块（``CHUNK_BYTES``）送入。
2. callback 收集 ``is_sentence_end`` 的 ``get_sentence()['text']``，stop 后拼装最终文本。
3. 主通道异常 + ``asr_fallback_enabled`` → ``_transcribe_local_fallback``（faster-whisper）；
   再失败 → 抛 ``ApiError``（503/502），不抛 ``NotImplementedYetError``。
4. 热词（``asr_hot_word_list``）、上下文（``asr_context_prompt``）、ITN（``asr_enable_itn``）
   通过 SDK 参数注入；具体参数名以百炼官方 SDK 为准，若 SDK 拒收未知参数则降级。
5. ``StreamingAsrSession`` 为真流式会话（边缘 API），P1 保留最小实现供后续 P2 接入实时推送。
6. dashscope / faster_whisper 均在函数内部导入，避免未装依赖时本模块导入即失败。
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.schemas.voice import VoiceAsrRequest, VoiceAsrResponse

logger = logging.getLogger(__name__)

#: 上行音频分块大小（字节）。百炼实时 ASR 推荐每帧 100~320ms 音频，
#: 16kHz/16bit/mono = 32KB/s，故 3200 字节 = 100ms。
CHUNK_BYTES = 3200

#: 每块之间的节流间隔（秒）。SDK 内部有缓冲，但过快 send_audio_frame 会撑爆队列。
CHUNK_INTERVAL = 0.05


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
    """dashscope 实时流式识别会话。

    生命周期：``open()`` → 多次 ``push_audio_chunk()`` → ``finish()``。
    内部维护一个 ``dashscope.audio.asr.Recognition`` 实例 + 结果收集 callback。
    P1 边缘 API：本类为后续 P2 实时推送（边说边出字）预留，本刀不深度联调。
    """

    def __init__(self, *, language: Optional[str] = None, session_id: Optional[str] = None) -> None:
        self.language = language if language is not None else (settings.asr_language or None)
        self.session_id = session_id
        self._closed = False
        self._recognition: Any = None
        self._collected: dict[str, Any] = {"sentences": [], "error": None}

    async def open(self) -> None:
        """建立与 dashscope 的实时识别 WebSocket 会话。"""
        if self._closed:
            raise ApiError(ErrorCode.PARAM_INVALID, "ASR 会话已关闭", http_status=400)

        try:
            from dashscope.audio.asr import (  # noqa: WPS433
                Recognition,
                RecognitionCallback,
                RecognitionResult,
            )
        except ImportError as exc:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"dashscope SDK 未安装：{exc}",
                http_status=503,
            ) from exc

        api_key = settings.require_dashscope_key()
        outer = self

        class _Callback(RecognitionCallback):  # type: ignore[misc]
            def on_event(self, result: RecognitionResult) -> None:  # noqa: D401
                try:
                    if result.is_sentence_end():
                        sent = result.get_sentence()
                        if isinstance(sent, dict) and "text" in sent:
                            outer._collected["sentences"].append(sent["text"])
                except Exception:  # noqa: BLE001
                    logger.exception("ASR callback on_event 解析失败")

            def on_complete(self) -> None:  # noqa: D401
                logger.debug("ASR 会话 onComplete")

            def on_error(self, exception: Exception) -> None:  # noqa: D401
                outer._collected["error"] = exception
                logger.warning("ASR 会话 onError: %s", exception)

        kwargs: dict[str, Any] = {
            "model": settings.asr_model,
            "format": "pcm",
            "sample_rate": 16000,
            "api_key": api_key,
            "callback": _Callback(),
        }
        if self.language:
            kwargs["language_hints"] = [self.language]

        self._recognition = Recognition(**kwargs)
        # Recognition.start 是阻塞握手，用 to_thread 避免阻塞事件循环
        await asyncio.to_thread(self._recognition.start)

    async def push_audio_chunk(self, chunk: bytes) -> Optional[str]:
        """上行一块音频，返回当前已确认的增量文本（若有）。

        P1 简化：本方法仅送入 SDK 缓冲，不返回增量（边说边出字属 P2 实时推送范畴）。
        """
        if self._recognition is None or self._closed:
            raise ApiError(ErrorCode.PARAM_INVALID, "ASR 会话未开启或已关闭", http_status=400)
        # send_audio_frame 同步、内部入队，调用频率受限；用 to_thread 避免阻塞
        await asyncio.to_thread(self._recognition.send_audio_frame, chunk)
        return None

    async def finish(self) -> AsrResult:
        """结束上行并返回最终识别结果。"""
        if self._recognition is None:
            raise ApiError(ErrorCode.PARAM_INVALID, "ASR 会话未开启", http_status=400)
        await asyncio.to_thread(self._recognition.stop)
        self._closed = True

        if self._collected["error"] is not None:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"dashscope ASR 调用失败：{self._collected['error']}",
                http_status=502,
            )

        text = "".join(self._collected["sentences"]).strip()
        return AsrResult(
            text=text,
            provider="bailian_streaming",
            session_id=self.session_id,
        )

    async def close(self) -> None:
        """关闭会话（幂等）。"""
        if self._closed:
            return
        self._closed = True
        if self._recognition is not None:
            try:
                await asyncio.to_thread(self._recognition.stop)
            except Exception:  # noqa: BLE001
                logger.debug("ASR 会话 close 异常（已忽略）")


async def _transcribe_via_dashscope(payload: VoiceAsrRequest) -> AsrResult:
    """云端主通道：dashscope 实时流式识别。

    实现：构造 ``Recognition`` + 自定义 callback，分块送入音频，
    stop 后从 callback 收集到的 ``is_sentence_end`` 句子拼接最终文本。
    """
    try:
        from dashscope.audio.asr import (  # noqa: WPS433
            Recognition,
            RecognitionCallback,
            RecognitionResult,
        )
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope SDK 未安装：{exc}",
            http_status=503,
        ) from exc

    api_key = settings.require_dashscope_key()
    audio_bytes = base64.b64decode(payload.audio_base64)

    collected: dict[str, Any] = {"sentences": [], "error": None}

    class _Callback(RecognitionCallback):  # type: ignore[misc]
        def on_event(self, result: RecognitionResult) -> None:  # noqa: D401
            try:
                if result.is_sentence_end():
                    sent = result.get_sentence()
                    if isinstance(sent, dict) and "text" in sent:
                        collected["sentences"].append(sent["text"])
            except Exception:  # noqa: BLE001
                logger.exception("ASR callback on_event 解析失败")

        def on_complete(self) -> None:  # noqa: D401
            logger.debug("ASR onComplete")

        def on_error(self, exception: Exception) -> None:  # noqa: D401
            collected["error"] = exception
            logger.warning("ASR onError: %s", exception)

    kwargs: dict[str, Any] = {
        "model": settings.asr_model,
        "format": payload.audio_format,
        "sample_rate": payload.sample_rate,
        "api_key": api_key,
        "callback": _Callback(),
    }
    if settings.asr_language:
        kwargs["language_hints"] = [settings.asr_language]

    # 可选参数：仅当配置存在时注入；SDK 若不收会抛 TypeError，捕获后降级再试一次
    optional_params: dict[str, Any] = {}
    if settings.asr_enable_itn:
        optional_params["enable_itn"] = True
    if settings.asr_hot_word_list:
        optional_params["hot_words"] = settings.asr_hot_word_list
    if settings.asr_context_prompt:
        optional_params["context_prompt"] = settings.asr_context_prompt

    def _run_sync(use_optional: bool = True) -> None:
        params = {**kwargs, **(optional_params if use_optional else {})}
        recognition = Recognition(**params)
        recognition.start()
        for i in range(0, len(audio_bytes), CHUNK_BYTES):
            recognition.send_audio_frame(audio_bytes[i : i + CHUNK_BYTES])
            time.sleep(CHUNK_INTERVAL)
        recognition.stop()

    try:
        await asyncio.to_thread(_run_sync, True)
    except TypeError as exc:
        # SDK 不收某个 optional 参数 → 移除 optional 后重试一次
        logger.warning("ASR 可选参数被 SDK 拒收，降级重试：%s", exc)
        try:
            await asyncio.to_thread(_run_sync, False)
        except Exception as exc2:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"dashscope ASR 调用失败：{exc2}",
                http_status=502,
            ) from exc2
    except Exception as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope ASR 调用失败：{exc}",
            http_status=502,
        ) from exc

    if collected["error"] is not None:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope ASR 回调失败：{collected['error']}",
            http_status=502,
        )

    text = "".join(collected["sentences"]).strip()
    return AsrResult(
        text=text,
        provider="bailian_streaming",
        session_id=payload.session_id,
    )


# faster-whisper 模型缓存：避免每次调用重复加载（进程内单例）
_faster_whisper_cache: dict[tuple[str, str], Any] = {}


def _get_faster_whisper_model(model_size: str, device: str) -> Any:
    """加载 faster-whisper 模型（带缓存）。"""
    cache_key = (model_size, device)
    if cache_key in _faster_whisper_cache:
        return _faster_whisper_cache[cache_key]

    try:
        from faster_whisper import WhisperModel  # noqa: WPS433
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"faster-whisper 未安装：{exc}",
            http_status=503,
        ) from exc

    model = WhisperModel(model_size, device=device, compute_type="int8" if device == "cpu" else "float16")
    _faster_whisper_cache[cache_key] = model
    return model


async def _transcribe_local_fallback(payload: VoiceAsrRequest) -> AsrResult:
    """断网兜底：faster-whisper 本地识别。

    仅在 ``settings.asr_fallback_enabled`` 为真且云端不可达时启用（由 ``transcribe`` 调度）。
    模型按 ``asr_fallback_model_size`` 加载，设备由 ``asr_fallback_device`` 决定。
    """
    import numpy as np  # noqa: WPS433

    audio_bytes = base64.b64decode(payload.audio_base64)

    # PCM 16bit → numpy int16 → float32（faster-whisper 要求 float32，归一化到 [-1, 1]）
    audio_int16 = np.frombuffer(audio_bytes, dtype=np.int16)
    audio_float32 = audio_int16.astype(np.float32) / 32768.0

    model = _get_faster_whisper_model(settings.asr_fallback_model_size, settings.asr_fallback_device)
    language = settings.asr_language or None

    def _run_sync() -> str:
        segments, _info = model.transcribe(audio_float32, language=language, beam_size=5)
        return "".join(seg.text for seg in segments).strip()

    try:
        text = await asyncio.to_thread(_run_sync)
    except Exception as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"faster-whisper 本地识别失败：{exc}",
            http_status=502,
        ) from exc

    return AsrResult(
        text=text,
        provider="faster_whisper",
        is_fallback=True,
        session_id=payload.session_id,
    )


async def transcribe(payload: VoiceAsrRequest) -> VoiceAsrResponse:
    """语音识别入口：一次完整录音 → 文本。

    主通道：dashscope 实时流式 ASR（``asr_provider == "bailian_streaming"``）。
    断网兜底：faster-whisper 本地识别（``asr_provider == "local"`` 或主通道失败且
    ``asr_fallback_enabled`` 为真时启用）。

    Args:
        payload: 来自 ``POST /api/v1/voice/asr`` 的请求体。

    Returns:
        VoiceAsrResponse: 识别文本与使用的通道。
    """
    logger.info(
        "ASR 请求：provider=%s format=%s sample_rate=%s bytes=%d",
        settings.asr_provider,
        payload.audio_format,
        payload.sample_rate,
        len(payload.audio_base64),
    )

    use_local_first = settings.asr_provider == "local"
    fallback_enabled = settings.asr_fallback_enabled

    if use_local_first:
        # 显式选择 local 通道
        result = await _transcribe_local_fallback(payload)
        return VoiceAsrResponse(
            text=result.text,
            session_id=result.session_id or payload.session_id,
            provider=result.provider,
            is_fallback=result.is_fallback,
        )

    # 主通道：dashscope
    try:
        result = await _transcribe_via_dashscope(payload)
    except ApiError as exc:
        if not fallback_enabled:
            raise
        logger.warning("ASR 主通道失败，降级本地兜底：%s", exc)
        result = await _transcribe_local_fallback(payload)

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
