"""本文件用途
------------
语音合成（TTS）服务封装 —— 百炼云端通道。

依据契约
--------
- ``doc/架构决策记录.md`` §2（D19 云端 TTS：model 与 voice 必须**同系列**）、
  D31（P1 文本 → 音频整段返回）、D40（语音链路）
- ``doc/电子规划/p1/P1落地设计.md`` §3.4（TTS 实现要点）、§9.2（错误码映射）
- ``contracts/openapi/python-voice.yaml``（接口契约唯一真源）
- **G0-5 报告（实测）**：正确入口是 ``dashscope.audio.http_tts.HttpSpeechSynthesizer``，
  非流式调用返回 **``audio_url``（阿里 OSS 链接，24h 有效）**，
  ``get_audio_data()`` 在非流式下为空——需按 URL 下载取字节；
  ``qwen-audio-*-tts-flash`` **不能**用 ``dashscope.audio.tts.SpeechSynthesizer``
  或 ``dashscope.audio.tts_v2.SpeechSynthesizer``（会报 SDK 内部错 / ``400 url error``）。

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用（用户侧 JWT 鉴权），
并可能被 Agent 状态播报链路触发。

硬约束
------
- model 与 voice 取自 ``settings``，**不硬编码**；
- 跨系列会返回 ``InvalidParameter``，本模块对其做**专门的异常转换**（可读提示，
  而不是把百炼原始报错直接抛给前端）；
- **绝不**生成静音 / 占位音频冒充合成结果，失败就抛 ``ApiError(50001, http 502)``。

隐私约定
--------
日志只记录 model / voice / 文本长度 / 耗时，**绝不**记录待合成文本全文或密钥。
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError
from app.schemas.voice import VoiceTtsRequest, VoiceTtsResponse

logger = logging.getLogger(__name__)

#: ``HttpSpeechSynthesizer.call`` 的总超时（秒）。
TTS_CALL_TIMEOUT_SECONDS = 60.0

#: 下载合成音频（OSS 链接）的建连 / 读取超时（秒）。
TTS_DOWNLOAD_CONNECT_TIMEOUT = 5.0
TTS_DOWNLOAD_READ_TIMEOUT = 30.0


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


class TtsUpstreamError(ApiError):
    """TTS 上游失败（code 50001，HTTP 502）。"""

    def __init__(self, message: str, *, http_status: int = 502) -> None:
        super().__init__(ErrorCode.INTERNAL_ERROR, message, http_status=http_status)


def _translate_tts_error(status_code: int, code: str, message: str) -> TtsUpstreamError:
    """把百炼 TTS 的错误响应转成可读的 ``TtsUpstreamError``。

    重点：``InvalidParameter``（含 ``Engine error [411]``）表示 **model 与 voice 跨系列**，
    给出明确的可读提示，而不是把原始报错直接甩给前端（D19 / ADR §13）。
    """
    combined = f"{code} {message}"
    if "InvalidParameter" in combined or "Engine error" in combined:
        return TtsUpstreamError(
            "TTS 模型与音色不匹配（请检查 BAILIAN_TTS_MODEL 与 BAILIAN_TTS_VOICE 是否同系列）"
            f"：{message or code}"
        )
    return TtsUpstreamError(
        f"dashscope TTS 上游返回异常（status={status_code} code={code}）：{message}"
    )


async def _download_audio(audio_url: str) -> bytes:
    """按 G0-5 结论从 OSS 链接下载合成音频字节。

    非 200 或空体 → 抛 502，**绝不**返回空 / 静音冒充成功。
    """
    timeout = httpx.Timeout(TTS_DOWNLOAD_READ_TIMEOUT, connect=TTS_DOWNLOAD_CONNECT_TIMEOUT)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(audio_url)
    except httpx.HTTPError as exc:
        raise TtsUpstreamError(f"下载合成音频失败（连接异常）：{exc}") from exc

    if response.status_code != 200:
        raise TtsUpstreamError(f"下载合成音频失败，上游状态码 {response.status_code}")

    audio = response.content
    if not audio:
        raise TtsUpstreamError("下载的合成音频为空")
    return audio


def _call_synthesizer(text: str, *, api_key: str, instruction: str) -> Any:
    """同步调用 ``HttpSpeechSynthesizer.call``（供 ``asyncio.to_thread`` 包装）。

    ``instruction`` 通过 kwargs 透传到请求体 ``input``（SDK 会把非 None 的 kwargs
    合并进 ``input``）。若该模型不支持该字段，上游会返回错误，由调用方做一次
    「去除 instruction」的重试（见 ``_synthesize_via_dashscope``）。
    """
    from dashscope.audio.http_tts import HttpSpeechSynthesizer  # noqa: WPS433

    kwargs: dict[str, Any] = {}
    if instruction:
        kwargs["instruction"] = instruction
    return HttpSpeechSynthesizer.call(
        model=settings.bailian_tts_model,
        text=text,
        voice=settings.bailian_tts_voice,
        audio_format=settings.bailian_tts_format,
        sample_rate=settings.bailian_tts_sample_rate,
        api_key=api_key,
        **kwargs,
    )


async def _synthesize_via_dashscope(payload: VoiceTtsRequest) -> TtsResult:
    """云端主通道：``dashscope.audio.http_tts.HttpSpeechSynthesizer`` 非流式合成。

    流程：``call(text)`` → 校验 ``status_code`` → 取 ``audio_url`` →
    ``httpx`` 下载 → 返回字节。全程超时保护与异常转换。
    """
    try:
        from dashscope.audio.http_tts import HttpSpeechSynthesizer  # noqa: F401,WPS433
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope SDK 未安装：{exc}",
            http_status=503,
        ) from exc

    api_key = settings.require_dashscope_key()
    instruction = (payload.instruction or settings.bailian_tts_instruction or "").strip()

    async def _invoke(with_instruction: bool) -> Any:
        return await asyncio.wait_for(
            asyncio.to_thread(
                _call_synthesizer,
                payload.text,
                api_key=api_key,
                instruction=instruction if with_instruction else "",
            ),
            timeout=TTS_CALL_TIMEOUT_SECONDS,
        )

    started = time.monotonic()
    try:
        result = await _invoke(with_instruction=True)
    except asyncio.TimeoutError as exc:
        raise TtsUpstreamError("dashscope TTS 调用超时") from exc
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TtsUpstreamError(f"dashscope TTS 调用失败：{exc}") from exc

    # instruction 不被当前模型接受时（上游 400），去掉后重试一次并忽略该参数。
    status_code = int(getattr(result, "status_code", 0) or 0)
    if status_code != 200 and instruction:
        logger.warning(
            "TTS 携带 instruction 失败（status=%s），去除 instruction 重试一次",
            status_code,
        )
        try:
            result = await _invoke(with_instruction=False)
        except asyncio.TimeoutError as exc:
            raise TtsUpstreamError("dashscope TTS 调用超时") from exc
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise TtsUpstreamError(f"dashscope TTS 调用失败：{exc}") from exc
        status_code = int(getattr(result, "status_code", 0) or 0)

    if status_code != 200:
        raise _translate_tts_error(
            status_code,
            str(getattr(result, "code", "") or ""),
            str(getattr(result, "message", "") or ""),
        )

    audio_url = getattr(result, "audio_url", None)
    if not audio_url:
        raise TtsUpstreamError("dashscope TTS 未返回音频链接（audio_url 为空）")

    audio = await _download_audio(str(audio_url))
    elapsed = time.monotonic() - started
    logger.info(
        "TTS 合成完成：model=%s voice=%s format=%s sample_rate=%s audio_bytes=%d elapsed=%.2fs",
        settings.bailian_tts_model,
        settings.bailian_tts_voice,
        settings.bailian_tts_format,
        settings.bailian_tts_sample_rate,
        len(audio),
        elapsed,
    )
    return TtsResult(
        audio=audio,
        audio_format=settings.bailian_tts_format,
        sample_rate=settings.bailian_tts_sample_rate,
        session_id=payload.session_id,
    )


class StreamingTtsSession:
    """P2 实时流式合成会话（**骨架，本任务不实现**）。

    TODO(P2)：依据 ADR D31，P1 采用整段合成后一次性返回音频；
    「边合成边播」的流式形态推迟到 P2，本类仅保留接口占位。
    """

    def __init__(
        self,
        *,
        session_id: Optional[str] = None,
        instruction: Optional[str] = None,
    ) -> None:
        self.session_id = session_id
        self.instruction = instruction

    async def open(self) -> None:
        """TODO(P2)：建立流式合成会话（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("TTS 流式会话属 P2（ADR D31）")

    async def push_text(self, text_chunk: str) -> None:  # noqa: ARG002
        """TODO(P2)：流式追加文本片段（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("TTS 流式会话属 P2（ADR D31）")

    async def finish(self) -> TtsResult:
        """TODO(P2)：结束文本上行并返回音频（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("TTS 流式会话属 P2（ADR D31）")

    async def close(self) -> None:
        """TODO(P2)：关闭会话（幂等，ADR D31，P1 不做）。"""
        return None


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
        len(payload.text or ""),
    )

    if not payload.text or not payload.text.strip():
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
    "TtsUpstreamError",
    "synthesize",
    "tts_config_snapshot",
]