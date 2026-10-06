"""本文件用途
------------
桌面语音助手（Voice 页面）的语音识别 / 语音合成接口路由。

依据契约
--------
- ``contracts/openapi/python-voice.yaml``（G0-3 产出，语音接口契约唯一真源）
  - ``POST /api/v1/voice/asr`` 语音识别（整段上传，D31）
  - ``POST /api/v1/voice/tts`` 语音合成
  - securityScheme ``bearerAuth``：**用户侧 JWT**（浏览器里的 Vue 页面直接调用）
- ``doc/架构决策记录.md``
  - §2 技术栈（D18/D19/D26）：ASR ``qwen-audio-3.1-asr-flash-streaming``、
    TTS ``qwen-audio-3.1-tts-flash`` + 音色 ``longanwen_v3.1``
  - **D40**：ASR 双通道 —— 云端走 DashScope WebSocket，本地走 SenseVoice-Small 独立 HTTP 服务
  - **D31**：P1 为整段上传，流式端点属 P2
  - **§8（纠正项 C1）**：用户侧接口一律走 JWT；前端持不了内部密钥，因此语音接口
    **不得**使用 ``X-Internal-Key``
- ``doc/电子规划/p1/P1落地设计.md`` §三（语音链路）、§八（Voice.vue 前端）、§九（错误码）
- ``app/schemas/voice.py``（本组接口的入参出参模型）

主要责任模块
------------
routers 层；实现委托 ``app/services/asr.py`` / ``app/services/tts.py``。

鉴权说明（纠正项 C1：由内部密钥改为用户侧 JWT）
-----------------------------------------------
本路由的鉴权依赖为 ``require_jwt_user``：从 ``Authorization: Bearer <JWT>`` 解析并
**真实校验签名**（HS256/HS384/HS512，``hmac.compare_digest`` 常量时间比较），
再校验 ``exp`` 与解析 ``user_id``。

实现要点：
- 复用 ``app/routers/ws.py`` 的 JWT 校验逻辑（``validate_token`` / ``WsAuthError`` /
  ``JwtIdentity``），不另写一套；
- 但先调用 ``settings.require_jwt_secret()`` **强制要求密钥存在**。这样即便
  ``validate_token`` 在密钥缺失时会退化为「只验结构不验签名」，本依赖也在调用它之前
  就以 500 fail-closed 拒绝，**绝不**把「只验结构」的安全缺口扩散到语音接口。
- 缺失/非法/过期 Token 一律返回 HTTP 401 + code 40101，且日志中**绝不**打印 Token 明文。

上传上限校验
------------
依据【已知陷阱】第 12 条，上限校验（``settings.voice_upload_max_bytes``）放在
**service 层**（``app/services/asr.py``），在「base64 解码之后、调用上游之前」执行，
超限抛 ``ApiError(PARAM_INVALID, http 413)``；并先用字符串长度粗筛再解码，避免超大输入耗内存。
本层只做鉴权与转发，不再重复校验。
"""

from __future__ import annotations

import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header

from app.core.config import settings
from app.routers.ws import JwtIdentity, WsAuthError, validate_token
from app.schemas.common import ApiError, ErrorCode, InternalResponse
from app.schemas.voice import (
    VoiceAsrRequest,
    VoiceAsrResponse,
    VoiceTtsRequest,
    VoiceTtsResponse,
)
from app.services import asr, tts

logger = logging.getLogger(__name__)


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    """从 ``Authorization`` 头解析 Bearer Token；非法或缺失返回 ``None``。

    只做 scheme 判别与取值，不做任何校验；校验由 ``validate_token`` 负责。
    """
    if authorization is None or not authorization.strip():
        return None
    scheme, _, value = authorization.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = value.strip()
    return token or None


async def require_jwt_user(
    authorization: Annotated[
        Optional[str],
        Header(
            alias="Authorization",
            description="用户侧 JWT，形如 ``Bearer <token>``（与 Java 端 SaToken 同密钥）",
        ),
    ] = None,
) -> JwtIdentity:
    """语音接口的 JWT 鉴权依赖（纠正项 C1：替代 ``require_internal_key``）。

    流程：
    1. ``settings.require_jwt_secret()`` 强制要求 ``JWT_SECRET`` 已配置（fail-closed）；
    2. 解析 ``Authorization: Bearer <JWT>``；
    3. 复用 ``app/routers/ws.py`` 的 ``validate_token`` 做真实签名/有效期/身份校验；
    4. 任一环节失败 → HTTP 401 + code 40101（密钥缺失 → 500，属服务端配置错误）。

    安全约束：Token 明文只用于校验，绝不写入日志或响应体。
    """
    # 1) fail-closed：JWT_SECRET 未配置时直接拒绝，绝不退化为「只验结构」
    try:
        settings.require_jwt_secret()
    except RuntimeError as exc:
        logger.error("拒绝语音接口调用：JWT_SECRET 未配置（不得跳过签名校验）")
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc

    # 2) 解析 Authorization 头
    token = _extract_bearer_token(authorization)
    if token is None:
        logger.warning("语音接口鉴权失败：缺少或非法的 Authorization 头")
        raise ApiError(ErrorCode.UNAUTHORIZED, "未登录或 Token 失效", http_status=401)

    # 3) 真实校验签名（密钥已在第 1 步确保存在，validate_token 会做 HMAC 校验）
    try:
        identity = validate_token(token)
    except WsAuthError as exc:
        # 只回显失败原因，绝不回显 Token 明文
        logger.warning("语音接口鉴权失败：%s", exc)
        raise ApiError(ErrorCode.UNAUTHORIZED, "未登录或 Token 失效", http_status=401) from exc

    logger.debug("语音接口鉴权通过：user_id=%s", identity.user_id)
    return identity


router = APIRouter(
    prefix="/api/v1/voice",
    tags=["voice"],
    dependencies=[Depends(require_jwt_user)],
)


@router.post(
    "/asr",
    response_model=InternalResponse,
    summary="语音识别（一次完整录音 → 文本，D31 整段上传）",
)
async def recognize_speech(payload: VoiceAsrRequest) -> InternalResponse:
    """把一段录音转写为文本（P1 整段上传形态，D31）。

    通道由 ``settings.asr_provider`` 决定：``bailian_streaming``（云端，DashScope）或
    ``local``（本地 SenseVoice-Small 独立服务，D40）；``ASR_FALLBACK_ENABLED=true`` 时
    主通道可判定失败会自动切到另一条（``is_fallback=True``，``provider`` 为实际使用的通道）。
    流式（边说边出字）属 P2。
    """
    logger.info(
        "收到语音识别请求：format=%s sample_rate=%s language=%s",
        payload.audio_format,
        payload.sample_rate,
        payload.language,
    )
    result: VoiceAsrResponse = await asr.transcribe(payload)
    logger.info(
        "语音识别完成：provider=%s is_fallback=%s text_length=%d",
        result.provider,
        result.is_fallback,
        len(result.text),
    )
    return InternalResponse(data=result.model_dump())


@router.post(
    "/tts",
    response_model=InternalResponse,
    summary="语音合成（文本 → 音频）",
)
async def synthesize_speech(payload: VoiceTtsRequest) -> InternalResponse:
    """把文本合成为可播放音频。

    走 DashScope ``HttpSpeechSynthesizer``（G0-5 实测入口），返回 ``audio_url`` 后由
    service 层按 URL 下载真实音频；模型与音色必须同系列配对
    （``settings.bailian_tts_model`` / ``bailian_tts_voice``），跨系列会被上游
    以 ``InvalidParameter`` 拒绝，service 层做专门的可读转换。
    """
    logger.info(
        "收到语音合成请求：text_length=%d session_id=%s",
        len(payload.text),
        payload.session_id,
    )
    result: VoiceTtsResponse = await tts.synthesize(payload)
    logger.info(
        "语音合成完成：format=%s sample_rate=%s audio_bytes≈%d",
        result.audio_format,
        result.sample_rate,
        len(result.audio_base64) * 3 // 4,
    )
    return InternalResponse(data=result.model_dump())


__all__ = ["require_jwt_user", "router"]