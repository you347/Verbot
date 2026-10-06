"""本文件用途
------------
语音识别（ASR）服务封装 —— D40 双通道实现。

依据契约
--------
- ``doc/架构决策记录.md`` §2（D18 云端 ASR）、D26（音频格式）、D31（P1 整段上传，
  流式端点属 P2）、D40（语音双通道：云端 + 本地独立服务）
- ``doc/电子规划/p1/P1落地设计.md`` §3.1~§3.3、§10.0（双通道配置语义）、
  §10.2（兜底开关新语义）、§10.5（本地通道对接约定）、§9.2（错误码映射）
- ``contracts/openapi/python-voice.yaml``（接口契约唯一真源）
- G0-5 报告（实测）：云端通道 model=``qwen-audio-3.1-asr-flash-streaming``，
  接口 = ``dashscope.audio.asr.Recognition``（dashscope 原生 SDK，非 OpenAI 兼容）
- G0-7 报告（实测）：本地通道 = SenseVoice-Small **独立 HTTP 服务**，接口形态为
  OpenAI 兼容 ``POST {base}/v1/audio/transcriptions``（multipart: ``file`` + ``model`` + ``language``）

双通道语义
----------
- 云端通道：百炼实时型号，走 ``dashscope.audio.asr.Recognition`` 的 WebSocket 流式协议；
- 本地通道：调用 **G0-7 部署的独立服务**（httpx 直连），本模块只做客户端，
  **不加载任何本地模型**（不引入 faster-whisper / funasr / torch）；
- ``settings.asr_provider`` 选定主通道（``"bailian_streaming"`` / ``"local"``）；
- ``settings.asr_fallback_enabled`` 为真时，主通道遇「可判定失败」（连接失败 / 超时 /
  上游 5xx）才自动切到另一条通道；参数错误、鉴权缺失与「本地通道未配置」不切换。

主要责任模块
------------
services 层；由 ``app/routers/voice.py`` 调用（用户侧 JWT 鉴权）。

隐私约定
--------
日志只记录音频格式 / 采样率 / 字节数 / 耗时 / 通道名，**绝不**记录音频内容、
识别文本全文或任何密钥；识别文本最多在调试级记录前若干字符（见 ``_LOG_TEXT_PREFIX``）。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import logging
import re
import time
import wave
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError
from app.schemas.voice import VoiceAsrRequest, VoiceAsrResponse

logger = logging.getLogger(__name__)

#: 云端通道上行音频分块大小（字节）。百炼实时 ASR 建议每帧 100ms 左右，
#: 16kHz/16bit/mono = 32KB/s，故 3200 字节 = 100ms。
CHUNK_BYTES = 3200

#: 每块之间的节流间隔（秒）。过快送入会撑爆 SDK 内部队列。
CHUNK_INTERVAL = 0.05

#: 云端整段识别的总超时（秒）。防 ``Recognition.stop()`` 等待最终结果时无限挂起。
CLOUD_TIMEOUT_SECONDS = 60.0

#: 本地通道 HTTP 建连超时（秒）。
LOCAL_CONNECT_TIMEOUT = 5.0

#: 本地通道 HTTP 读取超时（秒）。本地服务是 CPU/GPU 同步阻塞推理，
#: 首包可能达数秒（G0-7 实测 P95≈0.34s，但换机/冷启动会慢），
#: 取一个宽容值避免把「慢」误判成「不可用」。
LOCAL_READ_TIMEOUT = 120.0

#: 本地服务要求的 model 字段值。G0-7 的 svc_server.py 以 ``Form("sensevoice")``
#: 声明该字段（实际未被服务端使用），此处按服务端默认值填写。
LOCAL_ASR_MODEL_NAME = "sensevoice"

#: 本地通道 OpenAI 兼容路径（相对 base_url）。
LOCAL_ASR_PATH = "/v1/audio/transcriptions"

#: 调试日志中识别文本的最大保留字符数（隐私取舍：只保留前缀用于排障）。
_LOG_TEXT_PREFIX = 20

#: SenseVoice 输出中的语种/情感/事件标签（``<|zh|><|NEUTRAL|>...``）清理正则。
_SENSEVOICE_TAG_RE = re.compile(r"<\|[^|]*\|>")


@dataclass
class AsrResult:
    """ASR 领域结果（与传输层解耦）。"""

    text: str
    provider: str
    is_fallback: bool = False
    session_id: Optional[str] = None
    raw_events: list[dict[str, Any]] = field(default_factory=list)


class AsrUpstreamError(ApiError):
    """上游识别失败（code 50001，HTTP 502）。

    ``switchable`` 标记该失败是否允许自动切换另一条通道：
    连接失败 / 超时 / 上游 5xx 为 ``True``；参数错误、鉴权缺失、
    「本地通道未配置」等确定性失败为 ``False``。
    """

    def __init__(self, message: str, *, http_status: int = 502, switchable: bool = True) -> None:
        super().__init__(ErrorCode.INTERNAL_ERROR, message, http_status=http_status)
        self.switchable = switchable


def asr_config_snapshot() -> dict[str, Any]:
    """导出 ASR 相关配置快照（不含任何密钥），用于日志与自检。

    D40：不再读取 ``asr_fallback_model_size`` / ``asr_fallback_device``
    （前者仅兼容保留、后者作用于本地独立服务的部署，均非本进程行为）。
    """
    return {
        "provider": settings.asr_provider,
        "model": settings.asr_model,
        "language": settings.asr_language,
        "local_base_url_configured": bool(settings.asr_local_base_url_normalized),
        "fallback_enabled": settings.asr_fallback_enabled,
    }


def _strip_sensevoice_tags(text: str) -> str:
    """清理 SenseVoice 原始输出里的 ``<|...|>`` 语种/情感/事件标签。"""
    return _SENSEVOICE_TAG_RE.sub("", text)


def _local_transcriptions_url(base: str) -> str:
    """拼接本地服务的识别地址，兼容 base 是否已带 ``/v1`` 后缀。

    - ``.env.example`` 的取值形态：``http://127.0.0.1:10095``（不含 ``/v1``）；
    - **G0-7 报告 §九 的建议值形态**：``http://127.0.0.1:10095/v1``（已含 ``/v1``）。

    两种写法都必须得到同一个正确地址，避免出现 ``/v1/v1/audio/transcriptions``：
    Args:
        base: 已规范化（无末尾斜杠）的 ``settings.asr_local_base_url_normalized``。

    Returns:
        str: ``{base}/v1/audio/transcriptions``（若 base 已以 ``/v1`` 结尾则不再重复）。
    """
    root = base.rstrip("/")
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    return f"{root}{LOCAL_ASR_PATH}"


def _pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    """给裸 PCM（16bit / 单声道）加上 44 字节 WAV 头，供本地服务以文件形式读取。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm)
    return buf.getvalue()


def _local_audio_payload(payload: VoiceAsrRequest, audio_bytes: bytes) -> tuple[str, bytes, str]:
    """把上行音频整理成本地服务能读取的容器，返回 ``(filename, bytes, content_type)``。

    - ``pcm``：加 44 字节 WAV 头（标准库 ``wave``），不改 ``schemas/voice.py``；
    - ``wav``：原样透传；
    - ``mp3`` / ``opus``：原样透传（本地服务若无对应解码器会返回错误，如实上抛，
      不做静默降级）。

    说明：P1 上行默认就是 ``pcm``（D26），因此加 WAV 头是最常见的路径。
    """
    fmt = (payload.audio_format or "pcm").lower()
    if fmt == "pcm":
        return ("audio.wav", _pcm_to_wav(audio_bytes, payload.sample_rate), "audio/wav")
    if fmt == "wav":
        return ("audio.wav", audio_bytes, "audio/wav")
    return (f"audio.{fmt}", audio_bytes, f"audio/{fmt}")


def _decode_and_validate_audio(payload: VoiceAsrRequest) -> bytes:
    """Base64 解码音频并执行上传上限校验（在调用上游之前）。

    失败一律抛 ``ApiError(PARAM_INVALID, http 413/400)``：
    - 超出 ``voice_upload_max_bytes`` 或 ``voice_upload_max_seconds`` → 413（code 40001）；
    - Base64 非法或解码后为空 → 400（code 40001）。

    先用 Base64 字符串长度做粗筛（``len * 3/4 ≈ 原始字节数``）避免为超大输入先做完整解码。
    """
    b64 = payload.audio_base64 or ""
    max_bytes = settings.voice_upload_max_bytes
    estimated = len(b64) * 3 // 4
    if max_bytes and estimated > max_bytes:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"音频超过上传大小上限（约 {estimated} 字节 > {max_bytes} 字节）",
            http_status=413,
        )

    try:
        audio_bytes = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ApiError(ErrorCode.PARAM_INVALID, "音频 Base64 数据非法", http_status=400) from exc

    if not audio_bytes:
        raise ApiError(ErrorCode.PARAM_INVALID, "音频数据为空", http_status=400)

    if max_bytes and len(audio_bytes) > max_bytes:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"音频超过上传大小上限（{len(audio_bytes)} 字节 > {max_bytes} 字节）",
            http_status=413,
        )

    # 时长上限：仅对未压缩 PCM/WAV 有效（压缩格式字节数无法换算时长，跳过）。
    if payload.audio_format in ("pcm", "wav") and payload.sample_rate:
        seconds = len(audio_bytes) / (payload.sample_rate * 2)
        if settings.voice_upload_max_seconds and seconds > settings.voice_upload_max_seconds:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"音频超过上传时长上限（约 {seconds:.1f} 秒 > {settings.voice_upload_max_seconds} 秒）",
                http_status=413,
            )

    return audio_bytes


def _translate_cloud_error(exc: Exception) -> AsrUpstreamError:
    """把云端通道异常转换为可读的 ``AsrUpstreamError``（含是否可切换判定）。"""
    name = type(exc).__name__
    message = str(exc)
    lowered = message.lower()

    if "InvalidParameter" in name or "InvalidParameter" in message:
        return AsrUpstreamError(
            f"dashscope ASR 参数或模型不可用（InvalidParameter）：{message}",
            switchable=False,
        )
    if "auth" in name.lower() or "api key" in lowered or "unauthorized" in lowered:
        return AsrUpstreamError(f"dashscope ASR 鉴权失败：{message}", switchable=False)
    return AsrUpstreamError(f"dashscope ASR 调用失败：{message}", switchable=True)


async def _transcribe_via_dashscope(payload: VoiceAsrRequest) -> AsrResult:
    """云端主通道：百炼实时型号，走 ``dashscope.audio.asr.Recognition``。

    实现说明（P1 整段上传，D31）：
    1. 解码 + 上限校验（在调用上游之前）；
    2. 构造 ``Recognition`` + 结果收集 callback；
    3. ``start()`` → 按 ``CHUNK_BYTES`` 分帧 ``send_audio_frame()`` → ``stop()``；
    4. 从 callback 收集「句尾」（``end_time`` 非空）的 ``sentence.text`` 拼接为最终文本，
       中途未结束的中间结果不拼接（P1 不需要边说边出字）。

    注意：卡内旧假设的「手动模式 enable_turn_detection=False + 显式 commit()」
    属于 omni 实时接口（``qwen3-asr-flash-realtime``）；G0-5 实测本配置对应的接口是
    ``Recognition``，该接口无 commit 概念——「整段上传」由 send-all-frames + ``stop()``
    等价完成。

    超时保护：整段流程包在 ``asyncio.wait_for`` 内，超时按可切换的上游失败处理。
    """
    try:
        from dashscope.audio.asr import Recognition, RecognitionCallback  # noqa: WPS433
    except ImportError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"dashscope SDK 未安装：{exc}",
            http_status=503,
        ) from exc

    api_key = settings.require_dashscope_key()
    audio_bytes = _decode_and_validate_audio(payload)

    collected: dict[str, Any] = {"sentences": [], "error": None}

    class _Callback(RecognitionCallback):  # type: ignore[misc]
        """收集识别结果；只取句尾结果，不取中间增量。"""

        def on_open(self) -> None:  # noqa: D401
            logger.debug("ASR 云端会话已连接")

        def on_complete(self) -> None:  # noqa: D401
            logger.debug("ASR 云端会话已完成")

        def on_close(self) -> None:  # noqa: D401
            logger.debug("ASR 云端会话已关闭")

        def on_error(self, result: Any) -> None:  # noqa: D401
            # RecognitionCallback.on_error 收到的是 RecognitionResult
            message = getattr(result, "message", None) or str(result)
            collected["error"] = message
            logger.warning("ASR 云端回调报错：%s", message)

        def on_event(self, result: Any) -> None:  # noqa: D401
            try:
                sentence = result.get_sentence()
            except Exception:  # noqa: BLE001
                logger.debug("ASR 回调 get_sentence 解析失败", exc_info=True)
                return
            if (
                isinstance(sentence, dict)
                and sentence.get("text")
                and sentence.get("end_time") is not None
            ):
                collected["sentences"].append(sentence["text"])

    kwargs: dict[str, Any] = {
        "model": settings.asr_model,
        "format": payload.audio_format,
        "sample_rate": payload.sample_rate,
        "api_key": api_key,
        "callback": _Callback(),
    }
    # 语种提示：请求未指定则用配置项；两者都空则不注入。
    # 说明：热词（asr_hot_word_list）/ 上下文 Prompt（asr_context_prompt）/ ITN（asr_enable_itn）
    # 在 G0-5 实测的这一套接口（dashscope.audio.asr.Recognition + 该型号）里没有对应的
    # 可用传参（SDK 接受的 Recognition 参数仅见 recognition.py 的公开签名），
    # 故【不硬塞】——配置项保留待后续模型/接口支持，详见执行报告。
    language = payload.language or settings.asr_language
    if language:
        kwargs["language_hints"] = [language]

    def _run_sync() -> None:
        recognition = Recognition(**kwargs)
        recognition.start()
        try:
            for offset in range(0, len(audio_bytes), CHUNK_BYTES):
                recognition.send_audio_frame(audio_bytes[offset : offset + CHUNK_BYTES])
                time.sleep(CHUNK_INTERVAL)
        finally:
            try:
                recognition.stop()
            except Exception:  # noqa: BLE001
                logger.debug("ASR 云端 stop 异常（已忽略）", exc_info=True)

    started = time.monotonic()
    try:
        await asyncio.wait_for(asyncio.to_thread(_run_sync), timeout=CLOUD_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        raise AsrUpstreamError("dashscope ASR 调用超时", switchable=True) from exc
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _translate_cloud_error(exc) from exc

    elapsed = time.monotonic() - started
    if collected["error"] is not None:
        raise AsrUpstreamError(f"dashscope ASR 回调报错：{collected['error']}", switchable=True)

    text = "".join(collected["sentences"]).strip()
    logger.info(
        "ASR 云端完成：model=%s format=%s sample_rate=%s bytes=%d elapsed=%.2fs text_prefix=%r",
        settings.asr_model,
        payload.audio_format,
        payload.sample_rate,
        len(audio_bytes),
        elapsed,
        text[:_LOG_TEXT_PREFIX],
    )
    return AsrResult(
        text=text,
        provider="bailian_streaming",
        is_fallback=False,
        session_id=payload.session_id,
    )


async def _transcribe_local_fallback(payload: VoiceAsrRequest) -> AsrResult:
    """本地通道（D40）：调用 G0-7 部署的 SenseVoice-Small 独立 HTTP 服务。

    函数名中的 “fallback” 为历史命名：本函数既在 ``asr_provider == "local"``
    （本地为主通道）时被调用，也在自动切换时被调用。

    实现要点：
    - 地址取 ``settings.asr_local_base_url_normalized``；**为空即「未配置」**，
      直接抛明确的 ``AsrUpstreamError``（code 50001 / http 502，且不可切换），
      不拼畸形 URL、不静默返回空文本、不改走云端冒充成功；
    - 请求 ``POST {base}/v1/audio/transcriptions``，multipart 传
      ``file`` + ``model`` + ``language``；用 ``httpx`` 直连，**不引入 openai 包**；
    - 响应取 OpenAI 风格 ``text`` 字段（**不是**百炼的 ``output.sentence.text``）；
    - SenseVoice 标签按服务端已清理为前提，这里再清一道兜底，
      确保 ``<|...|>`` 不进入 ``AsrResult.text``；
    - 长 read timeout：本地服务是同步阻塞推理，首包可能数秒，
      超时太短会把「慢」误判成「不可用」（见 ``LOCAL_READ_TIMEOUT``）。

    ``is_fallback`` 由调用方（``transcribe``）按是否发生切换决定，本函数默认 ``False``。
    """
    base = settings.asr_local_base_url_normalized
    if not base:
        raise AsrUpstreamError(
            "本地语音通道未配置（ASR_LOCAL_BASE_URL 为空），无法使用本地识别",
            switchable=False,
        )

    audio_bytes = _decode_and_validate_audio(payload)

    if settings.asr_local_base_url != base:
        logger.debug("本地通道地址已规范化：%r -> %r", settings.asr_local_base_url, base)

    filename, container, content_type = _local_audio_payload(payload, audio_bytes)
    url = _local_transcriptions_url(base)
    timeout = httpx.Timeout(LOCAL_READ_TIMEOUT, connect=LOCAL_CONNECT_TIMEOUT)
    files = {"file": (filename, container, content_type)}
    data = {"model": LOCAL_ASR_MODEL_NAME, "language": settings.asr_language or "zh"}

    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(url, files=files, data=data)
    except httpx.HTTPError as exc:
        raise AsrUpstreamError(f"本地语音通道连接失败：{exc}", switchable=True) from exc

    elapsed = time.monotonic() - started
    if response.status_code != 200:
        raise AsrUpstreamError(
            f"本地语音通道返回异常状态码 {response.status_code}",
            switchable=True,
        )

    try:
        body = response.json()
    except ValueError as exc:
        raise AsrUpstreamError(
            f"本地语音通道响应无法解析为 JSON（status={response.status_code}）",
            switchable=True,
        ) from exc

    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        raise AsrUpstreamError(
            f"本地语音通道响应缺少 text 字段（status={response.status_code}）",
            switchable=True,
        )

    cleaned = _strip_sensevoice_tags(text).strip()
    logger.info(
        "ASR 本地通道完成：url=%s bytes=%d elapsed=%.2fs text_prefix=%r",
        url,
        len(container),
        elapsed,
        cleaned[:_LOG_TEXT_PREFIX],
    )
    return AsrResult(
        text=cleaned,
        provider="sensevoice_local",
        is_fallback=False,
        session_id=payload.session_id,
    )


class StreamingAsrSession:
    """P2 实时流式识别会话（**骨架，本任务不实现**）。

    TODO(P2)：依据 ADR **D31**，P1 采用 HTTP 整段上传（见 ``transcribe``），
    「边说边出字」的流式音频 WebSocket 端点推迟到 P2，本类仅保留接口占位。
    """

    def __init__(self, *, language: Optional[str] = None, session_id: Optional[str] = None) -> None:
        self.language = language
        self.session_id = session_id

    async def open(self) -> None:
        """TODO(P2)：建立流式会话（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("ASR 流式会话属 P2（ADR D31）")

    async def push_audio_chunk(self, chunk: bytes) -> Optional[str]:  # noqa: ARG002
        """TODO(P2)：上行音频块并返回增量文本（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("ASR 流式会话属 P2（ADR D31）")

    async def finish(self) -> AsrResult:
        """TODO(P2)：结束上行并返回最终结果（ADR D31，P1 不做）。"""
        raise NotImplementedYetError("ASR 流式会话属 P2（ADR D31）")

    async def close(self) -> None:
        """TODO(P2)：关闭会话（幂等，ADR D31，P1 不做）。"""
        return None


async def transcribe(payload: VoiceAsrRequest) -> VoiceAsrResponse:
    """语音识别入口：一次完整录音 → 文本（D40 双通道）。

    主通道由 ``settings.asr_provider`` 选定（分派逻辑保持不变）：
    - ``"local"`` → 本地通道（``_transcribe_local_fallback``）
    - 其余 → 云端通道（``_transcribe_via_dashscope``）

    自动切换：仅当 ``settings.asr_fallback_enabled`` 为真、且主通道失败
    被判定为「可判定失败」（``AsrUpstreamError.switchable``）时，才改用另一条通道，
    并置 ``is_fallback=True``、``provider`` 写**实际使用**的通道。

    两条通道的失败信息都保留原样上抛（不会用一个笼统的「识别失败」覆盖根因）。
    """
    logger.info(
        "ASR 请求：provider=%s format=%s sample_rate=%s b64_len=%d",
        settings.asr_provider,
        payload.audio_format,
        payload.sample_rate,
        len(payload.audio_base64 or ""),
    )

    if settings.asr_provider == "local":
        try:
            result = await _transcribe_local_fallback(payload)
        except ApiError as exc:
            if not settings.asr_fallback_enabled or not getattr(exc, "switchable", False):
                raise
            logger.warning("ASR 主通道(local)失败，自动切换云端：%s", exc)
            result = await _transcribe_via_dashscope(payload)
            result.is_fallback = True
    else:
        try:
            result = await _transcribe_via_dashscope(payload)
        except ApiError as exc:
            if not settings.asr_fallback_enabled or not getattr(exc, "switchable", False):
                raise
            logger.warning("ASR 主通道(bailian_streaming)失败，自动切换本地：%s", exc)
            result = await _transcribe_local_fallback(payload)
            result.is_fallback = True

    return VoiceAsrResponse(
        text=result.text,
        session_id=result.session_id or payload.session_id,
        provider=result.provider,
        is_fallback=result.is_fallback,
    )


__all__ = [
    "AsrResult",
    "AsrUpstreamError",
    "StreamingAsrSession",
    "asr_config_snapshot",
    "transcribe",
]