"""本文件用途
------------
语音合成（TTS）服务封装。

依据契约
--------
- ``scaffold_spec.md`` §8：TTS 选型 ``qwen-audio-3.1-tts-flash`` + 音色 ``longanwen_v3.1``，
  **模型与音色必须同系列配对**，混用会返回 InvalidParameter；
  走 dashscope **WebSocket 实时合成**（包路径 ``dashscope.audio.tts_v2``）。
- ``ai-python/.env.example``：TTS_* 全部配置项（provider、模型、音色、格式、采样率、指令控制）。
- ``ai-python/app/core/config.py``（已存在，禁止改写）：配置读取入口 ``settings``。
- ``contracts/ws/events.md`` §5.6：``tts_request`` 事件（Python → Vue，可选）约定 ``session_id``。

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用，并可能被 Agent 状态播报链路触发。

实现说明（P1 第四刀，2026-10-06）
--------------------------------
1. ``synthesize`` 主入口：用 ``dashscope.audio.tts_v2.SpeechSynthesizer`` 的 ``call(text)``
   非流式同步阻塞调用，一次性返回完整音频 bytes；用 ``asyncio.to_thread`` 包装为 async。
2. 参数：``model=settings.bailian_tts_model``、``voice=settings.bailian_tts_voice``、
   ``format`` 通过 ``_resolve_audio_format_enum`` 把 settings 字符串映射到 SDK 的 AudioFormat 枚举；
   ``instruction`` 通过 ``additional_params={'instruction': ...}`` 注入（payload 优先于 settings）。
3. **model 与 voice 必须同系列**（settings 已配对 qwen-audio-3.1-tts-flash + longanwen_v3.1）。
4. SDK 拒收 ``additional_params`` 时降级重试（捕获 TypeError 后移除该参数再调一次）。
5. 失败兜底：TTS 没有 local fallback（不像 ASR 有 faster-whisper），失败直接抛
   ``ApiError(ErrorCode.INTERNAL_ERROR, ..., http_status=502)``；SDK 未安装抛 503。
6. ``StreamingTtsSession`` 为真流式会话（边缘 API），P1 保留最小实现供 P2 与 LLM
   边生成边合成对接（``streaming_call`` + ``streaming_complete``）。
7. dashscope 在函数内部导入，避免未装依赖时本模块导入即失败。
8. 不再抛 ``NotImplementedYetError``；保留 ``tts_config_snapshot()`` 自检函数。
"""

from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.schemas.voice import VoiceTtsRequest, VoiceTtsResponse

logger = logging.getLogger(__name__)


@dataclass
class TtsResult:
    """TTS 领域结果（与传输层解耦）。"""

    audio: bytes
    audio_format: str
    sample_rate: int
    session_id: Optional[str] = None


def tts_config_snapshot() -> dict[str, Any]:
    """导出 TTS 相关配置快照（不含任何密钥），用于日志与自检。"""
    return {
        "provider": settings.tts_provider,
        "model": settings.bailian_tts_model,
        "voice": settings.bailian_tts_voice,
        "audio_format": settings.bailian_tts_format,
        "sample_rate": settings.bailian_tts_sample_rate,
        "has_instruction": bool(settings.bailian_tts_instruction),
    }


def _resolve_audio_format_enum(format_str: str, sample_rate: int) -> Any:
    """把 settings 的字符串格式 + 采样率映射到 SDK 的 ``AudioFormat`` 枚举。

    SDK 的 ``AudioFormat`` 枚举命名约定为 ``<FORMAT>_<SR>HZ_MONO_<BITRATE_OR_BIT>``，
    例如 ``MP3_24000HZ_MONO_256KBPS`` / ``PCM_22050HZ_MONO_16BIT``。
    本函数仅匹配项目当前支持的 mp3/pcm/wav/opus × 24000/16000 组合；
    找不到匹配时返回 ``None``，调用方据此跳过 format 参数让 SDK 用默认值。
    """
    try:
        from dashscope.audio.tts_v2 import AudioFormat as SdkAudioFormat  # noqa: WPS433
    except ImportError:
        return None

    fmt_upper = format_str.upper()
    sr = int(sample_rate)
    candidates: list[str] = []
    if fmt_upper == "MP3":
        candidates = [f"MP3_{sr}HZ_MONO_256KBPS", f"MP3_{sr}HZ_MONO_128KBPS"]
    elif fmt_upper == "PCM":
        candidates = [f"PCM_{sr}HZ_MONO_16BIT"]
    elif fmt_upper == "WAV":
        candidates = [f"WAV_{sr}HZ_MONO_16BIT"]
    elif fmt_upper == "OPUS":
        candidates = [f"OPUS_{sr}HZ_MONO_24KBPS"]

    for name in candidates:
        if hasattr(SdkAudioFormat, name):
            return getattr(SdkAudioFormat, name)
    return None


def _build_synth_kwargs(*, callback: Any, instruction: Optional[str]) -> dict[str, Any]:
    """构造 SpeechSynthesizer 初始化参数。

    Args:
        callback: ``ResultCallback`` 子类实例。
        instruction: 自然语言控制语速情绪；为空表示不启用。

    Returns:
        传入 ``SpeechSynthesizer(**kwargs)`` 的参数字典。
    """
    kwargs: dict[str, Any] = {
        "model": settings.bailian_tts_model,
        "voice": settings.bailian_tts_voice,
        "callback": callback,
    }
    fmt_enum = _resolve_audio_format_enum(
        settings.bailian_tts_format,
        settings.bailian_tts_sample_rate,
    )
    if fmt_enum is not None:
        kwargs["format"] = fmt_enum
    if instruction:
        # SDK 1.23.4+ 支持 additional_params；拒收时由调用方降级重试
        kwargs["additional_params"] = {"instruction": instruction}
    return kwargs


def _instantiate_synthesizer(kwargs: dict[str, Any]) -> Any:
    """构造 ``SpeechSynthesizer`` 实例，``additional_params`` 不被接受时降级重试。

    SDK 老版本构造方法不接受 ``additional_params`` 关键字，会抛 ``TypeError``；
    捕获后移除该参数再试一次，仅记录 warning，不阻断主流程。
    """
    try:
        from dashscope.audio.tts_v2 import SpeechSynthesizer  # noqa: WPS433
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope SDK 未安装：{exc}",
            http_status=503,
        ) from exc

    try:
        return SpeechSynthesizer(**kwargs)
    except TypeError as exc:
        if "additional_params" not in kwargs:
            raise
        logger.warning(
            "当前 dashscope SDK 不支持 additional_params，已降级移除 instruction： %s",
            exc,
        )
        kwargs.pop("additional_params", None)
        return SpeechSynthesizer(**kwargs)


async def _synthesize_via_dashscope(payload: VoiceTtsRequest) -> TtsResult:
    """云端主通道：dashscope TTS 实时合成（非流式阻塞调用）。

    实现：``SpeechSynthesizer.call(text)`` 同步阻塞返回完整音频 bytes，
    用 ``asyncio.to_thread`` 包装为 async；callback 仅用于事件追踪与兜底音频收集。
    """
    try:
        from dashscope.audio.tts_v2 import ResultCallback  # noqa: WPS433
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope SDK 未安装：{exc}",
            http_status=503,
        ) from exc

    api_key = settings.require_dashscope_key()
    audio_chunks: list[bytes] = []
    error_box: dict[str, Any] = {"error": None}

    class _Callback(ResultCallback):  # type: ignore[misc]
        def on_open(self) -> None:
            logger.debug("TTS WebSocket 已连接")

        def on_complete(self) -> None:
            logger.debug("TTS 合成 onComplete")

        def on_close(self) -> None:
            logger.debug("TTS WebSocket 已关闭")

        def on_error(self, message: str) -> None:
            error_box["error"] = message
            logger.warning("TTS onError: %s", message)

        def on_event(self, result: Any) -> None:
            try:
                frame = (
                    result.get_audio_frame()
                    if hasattr(result, "get_audio_frame")
                    else None
                )
                if frame:
                    audio_chunks.append(frame)
            except Exception:  # noqa: BLE001
                logger.exception("TTS callback on_event 解析失败")

        def on_data(self, data: bytes) -> None:
            # v2 新版回调（部分 SDK 版本用 on_data 替代 on_event 出音频帧）
            if data:
                audio_chunks.append(data)

    callback = _Callback()
    instruction = (payload.instruction or settings.bailian_tts_instruction).strip()
    kwargs = _build_synth_kwargs(callback=callback, instruction=instruction)

    def _run_sync() -> bytes:
        synthesizer = _instantiate_synthesizer(kwargs)
        # call() 阻塞返回完整音频 bytes（None 表示无音频）
        return synthesizer.call(payload.text) or b""

    try:
        result_bytes = await asyncio.to_thread(_run_sync)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope TTS 调用失败：{exc}",
            http_status=502,
        ) from exc

    # 优先用 call() 返回的 bytes；为空则用 callback 收集的 chunks
    if not result_bytes and audio_chunks:
        result_bytes = b"".join(audio_chunks)

    if error_box["error"] is not None:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope TTS 回调报错：{error_box['error']}",
            http_status=502,
        )

    if not result_bytes:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "dashscope TTS 未返回音频数据",
            http_status=502,
        )

    logger.info(
        "TTS 合成成功：model=%s voice=%s audio_bytes=%d",
        settings.bailian_tts_model,
        settings.bailian_tts_voice,
        len(result_bytes),
    )
    return TtsResult(
        audio=result_bytes,
        audio_format=settings.bailian_tts_format,
        sample_rate=settings.bailian_tts_sample_rate,
        session_id=payload.session_id,
    )


class StreamingTtsSession:
    """dashscope 实时合成会话（边缘 API）。

    生命周期：``open()`` → 多次 ``push_text()`` → ``finish()``。
    内部维护一个 ``SpeechSynthesizer`` 实例 + 结果收集 callback。
    P1 边缘 API：本类为后续 P2 与 LLM 边生成边合成对接预留，本刀不深度联调。
    """

    def __init__(
        self,
        *,
        session_id: Optional[str] = None,
        instruction: Optional[str] = None,
    ) -> None:
        self.session_id = session_id
        self.instruction = instruction
        self._synthesizer: Any = None
        self._closed = False
        self._audio_chunks: list[bytes] = []
        self._error: Optional[str] = None

    async def open(self) -> None:
        """建立与 dashscope 的实时合成 WebSocket 会话。"""
        if self._closed:
            raise ApiError(ErrorCode.PARAM_INVALID, "TTS 会话已关闭", http_status=400)

        try:
            from dashscope.audio.tts_v2 import ResultCallback  # noqa: WPS433
        except ImportError as exc:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"dashscope SDK 未安装：{exc}",
                http_status=503,
            ) from exc

        settings.require_dashscope_key()
        outer = self

        class _Callback(ResultCallback):  # type: ignore[misc]
            def on_open(self) -> None:
                logger.debug("TTS streaming WebSocket 已连接")

            def on_complete(self) -> None:
                logger.debug("TTS streaming 合成完成")

            def on_close(self) -> None:
                logger.debug("TTS streaming WebSocket 已关闭")

            def on_error(self, message: str) -> None:
                outer._error = message
                logger.warning("TTS streaming onError: %s", message)

            def on_event(self, result: Any) -> None:
                try:
                    frame = (
                        result.get_audio_frame()
                        if hasattr(result, "get_audio_frame")
                        else None
                    )
                    if frame:
                        outer._audio_chunks.append(frame)
                except Exception:  # noqa: BLE001
                    logger.exception("TTS streaming on_event 解析失败")

            def on_data(self, data: bytes) -> None:
                if data:
                    outer._audio_chunks.append(data)

        instruction = (self.instruction or settings.bailian_tts_instruction).strip()
        kwargs = _build_synth_kwargs(callback=_Callback(), instruction=instruction)
        # SpeechSynthesizer 实例化本身不会立即建连，调用 streaming_call/call 时才握手
        self._synthesizer = _instantiate_synthesizer(kwargs)

    async def push_text(self, text_chunk: str) -> None:
        """流式追加文本片段。"""
        if self._synthesizer is None or self._closed:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "TTS 会话未开启或已关闭",
                http_status=400,
            )
        # streaming_call 同步入队，用 to_thread 避免阻塞事件循环
        await asyncio.to_thread(self._synthesizer.streaming_call, text_chunk)

    async def finish(self) -> TtsResult:
        """结束文本上行并返回完整音频。"""
        if self._synthesizer is None:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "TTS 会话未开启",
                http_status=400,
            )
        await asyncio.to_thread(self._synthesizer.streaming_complete)
        self._closed = True

        if self._error is not None:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"dashscope TTS 流式回调报错：{self._error}",
                http_status=502,
            )

        audio = b"".join(self._audio_chunks)
        if not audio:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                "dashscope TTS 流式未返回音频数据",
                http_status=502,
            )
        return TtsResult(
            audio=audio,
            audio_format=settings.bailian_tts_format,
            sample_rate=settings.bailian_tts_sample_rate,
            session_id=self.session_id,
        )

    async def close(self) -> None:
        """关闭会话（幂等）。"""
        if self._closed:
            return
        self._closed = True
        if self._synthesizer is not None:
            try:
                await asyncio.to_thread(self._synthesizer.streaming_cancel)
            except Exception:  # noqa: BLE001
                logger.debug("TTS 会话 close 异常（已忽略）")


async def synthesize(payload: VoiceTtsRequest) -> VoiceTtsResponse:
    """语音合成入口：文本 → 音频。

    Args:
        payload: 来自 ``POST /api/v1/voice/tts`` 的请求体。

    Returns:
        VoiceTtsResponse: Base64 音频与格式信息。

    Raises:
        ApiError: 待合成文本为空（400）；dashscope SDK 未安装（503）或合成失败（502）。
    """
    logger.info(
        "TTS 请求：provider=%s model=%s voice=%s text_length=%d",
        settings.tts_provider,
        settings.bailian_tts_model,
        settings.bailian_tts_voice,
        len(payload.text),
    )

    if not payload.text.strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "待合成文本不能为空", http_status=400)

    result = await _synthesize_via_dashscope(payload)

    audio_b64 = base64.b64encode(result.audio).decode("ascii")
    return VoiceTtsResponse(
        audio_base64=audio_b64,
        audio_format=result.audio_format,  # type: ignore[arg-type]
        sample_rate=result.sample_rate,
        session_id=result.session_id,
    )


__all__ = [
    "StreamingTtsSession",
    "TtsResult",
    "synthesize",
    "tts_config_snapshot",
]
