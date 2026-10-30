"""本文件用途
------------
TTS provider 抽象（P3 / T36）：把「文本 → 音频字节」的通道从 ``services/tts.py`` 解耦，
新增 provider 时只实现 :class:`TtsProvider`，不改 ``services/tts.synthesize()`` 与 router。

依据契约
--------
- ``doc/电子规划/p3/P3落地设计.md`` §1.4（CosyVoice 只留接口与部署文档，**不实现调用**）
  与 §六 T36
- ``doc/架构决策记录.md`` D19（云端 TTS：model 与 voice 必须同系列）、D40（主服务不引入 torch）
- ``contracts/openapi/python-voice.yaml``（``/voice/tts``，本模块不改契约）
- G0-5 实测：``dashscope.audio.http_tts.HttpSpeechSynthesizer`` 非流式返回 ``audio_url``，
  需按 URL 下载取字节

边界
----
- 仅 ``bailian`` 有真实实现（原 ``tts.py`` 逻辑原样搬运，行为零变化）；
- ``edge`` 分支已废弃（ADR D19）：代码事实一直是走百炼，本模块按事实映射到百炼，
  **不新增假的 edge 实现**；
- 未知 provider 抛可读 ``ApiError``，**不静默回退**；
- CosyVoice 不在此实现（P3 只留接口 + 部署文档，见 ``CosyVoice-部署说明.md``）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional, Protocol, runtime_checkable

import httpx

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode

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


class TtsUpstreamError(ApiError):
    """TTS 上游失败（code 50001，HTTP 502）。"""

    def __init__(self, message: str, *, http_status: int = 502) -> None:
        super().__init__(ErrorCode.INTERNAL_ERROR, message, http_status=http_status)


@runtime_checkable
class TtsProvider(Protocol):
    """TTS provider 协议：新增通道只需实现这三项。

    - :meth:`synthesize`：文本 → 音频字节（失败抛 ``ApiError``）；
    - :attr:`audio_format`：返回值 ``audio_format`` 的来源（默认取 provider 配置）；
    - :attr:`sample_rate`：返回值 ``sample_rate`` 的来源。
    """

    name: str

    @property
    def audio_format(self) -> str:
        """该 provider 产出的音频容器格式（如 ``mp3``）。"""
        ...

    @property
    def sample_rate(self) -> int:
        """该 provider 产出的采样率（Hz）。"""
        ...

    async def synthesize(
        self,
        text: str,
        *,
        instruction: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> TtsResult:
        """合成整段音频；失败必须抛异常，**绝不**返回空 / 静音冒充成功。"""
        ...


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
    「去除 instruction」的重试。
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


class BailianTtsProvider:
    """百炼云端通道：``dashscope.audio.http_tts.HttpSpeechSynthesizer`` 非流式合成。

    流程：``call(text)`` → 校验 ``status_code`` → 取 ``audio_url`` →
    ``httpx`` 下载 → 返回字节。全程超时保护与异常转换（原 ``tts.py`` 行为原样保留）。
    """

    name = "bailian"

    @property
    def audio_format(self) -> str:
        return settings.bailian_tts_format

    @property
    def sample_rate(self) -> int:
        return settings.bailian_tts_sample_rate

    async def synthesize(
        self,
        text: str,
        *,
        instruction: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> TtsResult:
        try:
            from dashscope.audio.http_tts import HttpSpeechSynthesizer  # noqa: F401,WPS433
        except ImportError as exc:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"dashscope SDK 未安装：{exc}",
                http_status=503,
            ) from exc

        api_key = settings.require_dashscope_key()
        effective_instruction = (instruction or settings.bailian_tts_instruction or "").strip()

        async def _invoke(with_instruction: bool) -> Any:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    _call_synthesizer,
                    text,
                    api_key=api_key,
                    instruction=effective_instruction if with_instruction else "",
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
        if status_code != 200 and effective_instruction:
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
            "TTS 合成完成：provider=bailian model=%s voice=%s format=%s sample_rate=%s "
            "audio_bytes=%d elapsed=%.2fs",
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
            session_id=session_id,
        )


def get_tts_provider(provider_name: Optional[str] = None) -> TtsProvider:
    """按配置选择 TTS provider。

    - ``bailian``：百炼实现；
    - ``edge``：ADR D19 已废弃，代码事实一直是走百炼，故按事实映射（不新增假实现）；
    - 其它值：抛可读 ``ApiError``（配置错误不静默回退）。
    """
    name = (provider_name or settings.tts_provider or "").strip().lower()
    if name in ("bailian", "edge"):
        return BailianTtsProvider()
    raise ApiError(
        ErrorCode.INTERNAL_ERROR,
        f"不支持的 TTS provider：{name or '(空)'}（仅支持 bailian / edge）",
        http_status=500,
    )


__all__ = [
    "BailianTtsProvider",
    "TTS_CALL_TIMEOUT_SECONDS",
    "TTS_DOWNLOAD_CONNECT_TIMEOUT",
    "TTS_DOWNLOAD_READ_TIMEOUT",
    "TtsProvider",
    "TtsResult",
    "TtsUpstreamError",
    "get_tts_provider",
]
