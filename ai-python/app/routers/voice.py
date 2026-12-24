"""本文件用途
------------
桌面语音助手（Voice 页面）的语音识别 / 语音合成接口路由。

依据契约
--------
- ``contracts/openapi/python-voice.yaml``（G0-3 产出，语音接口契约唯一真源）
  - ``POST /api/v1/voice/asr`` 语音识别（整段上传，D31）
  - ``POST /api/v1/voice/tts`` 语音合成
  - ``GET  /api/v1/voice/wake/last`` 取走最近一次全局唤醒指令（2026-10-28，唤醒回落）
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

import asyncio
import json
import logging
import time
import uuid
from typing import Annotated, Optional

import numpy as np
from fastapi import APIRouter, Depends, Header, Query, Request, WebSocket
from starlette import status as ws_status

from app.core import state as core_state
from app.core.config import settings
from app.routers.ws import (
    JwtIdentity,
    WsAuthError,
    consume_ticket_jti,
    is_origin_allowed,
    validate_token,
    validate_ws_ticket,
)
from app.schemas.common import ApiError, ErrorCode
from app.schemas.voice import (
    VoiceAsrRequest,
    VoiceAsrResponse,
    VoiceTtsRequest,
    VoiceTtsResponse,
    WakeAckRequest,
    WakeAckResponse,
    WakeClaimRequest,
    WakeClaimResponse,
    WakeLastResponse,
    WakeModeRequest,
    WakeModeResponse,
    WakePresenceRequest,
    WakePresenceResponse,
    WakeQueueItem,
    WakeQueueResponse,
    WakeTtsPlayingRequest,
    WakeTtsPlayingResponse,
    WakeHealthResponse,
)
from app.schemas.voice_stream import (
    UPSTREAM_CLOSE,
    UPSTREAM_COMMIT,
    UpstreamFrameError,
    build_asr_error,
    parse_upstream_frame,
)
from app.services import asr, auth_session, tts
from app.services.vad import get_vad
from app.services import wake_arbitration as wake_arb
from app.services.wake import LAST_KEY, WakeConfig, WakeController, fallback_status

logger = logging.getLogger(__name__)

#: 语音流独立短票作用域（#2）：与 ws/agent_status 的 “ws” scope 不可互换。
VOICE_TICKET_SCOPE = "voice_stream"

#: HttpOnly Access Cookie 名（与 Java AuthCookieService.ACCESS_COOKIE 一致）
AUTH_COOKIE_NAME = "verbot_access"

#: Cookie 认证下写操作需携带的 CSRF 头与固定值（与 Java AuthCookieService 一致）
CSRF_HEADER = "X-Verbot-CSRF"
CSRF_HEADER_VALUE = "1"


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
    request: Request,
    authorization: Annotated[
        Optional[str],
        Header(
            alias="Authorization",
            description="用户侧 JWT，形如 ``Bearer <token>``（与 Java 端 SaToken 同密钥）",
        ),
    ] = None,
) -> JwtIdentity:
    """语音接口的用户鉴权依赖（Cookie 优先链路 + 兼容 Bearer 头）。

    2026-12-21 全量 HttpOnly Cookie 迁移后，浏览器/桌面壳不再把 JWT 放进 JS，
    而是由 Java 下发 ``verbot_access`` Cookie（HttpOnly + SameSite=Strict），
    浏览器直连 Python :8000 时自动携带（同源 localhost 同站）。为兼容脚本/CLI，
    仍接受 ``Authorization: Bearer <JWT>``。

    流程：
    1. ``settings.require_jwt_secret()`` 强制要求 ``JWT_SECRET`` 已配置（fail-closed）；
    2. 解析凭据：优先 Authorization 头，否则读 Cookie；
    3. Cookie 认证的非安全方法（POST/PUT/PATCH/DELETE）要求 ``X-Verbot-CSRF: 1``；
    4. 复用 ``app/routers/ws.py`` 的 ``validate_token`` 做真实签名/有效期/身份校验；
    5. 吊销状态回查（Java introspect），失败 fail-closed；
    6. 任一环节失败 → HTTP 401 + code 40101（CSRF 失败 403 + 40301）。

    安全约束：Token 明文只用于校验，绝不写入日志或响应体。
    """
    # 1) fail-closed：JWT_SECRET 未配置时直接拒绝，绝不退化为「只验结构」
    try:
        settings.require_jwt_secret()
    except RuntimeError as exc:
        logger.error("拒绝语音接口调用：JWT_SECRET 未配置（不得跳过签名校验）")
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc

    # 2) 解析凭据：Authorization 头优先（脚本/CLI），否则 HttpOnly Cookie（浏览器/桌面壳）
    token = _extract_bearer_token(authorization)
    from_cookie = False
    if token is None:
        cookie_token = request.cookies.get(AUTH_COOKIE_NAME)
        if cookie_token and cookie_token.strip():
            token = cookie_token.strip()
            from_cookie = True
    if token is None:
        logger.warning("语音接口鉴权失败：缺少 Cookie 或 Authorization 凭据")
        raise ApiError(ErrorCode.UNAUTHORIZED, "未登录或 Token 失效", http_status=401)

    # 3) Cookie 认证的写操作强制自定义 CSRF 头（跨站页面无法无预检附带该头）
    if from_cookie and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.headers.get(CSRF_HEADER) != CSRF_HEADER_VALUE:
            logger.warning("语音接口鉴权失败：Cookie 认证缺少 CSRF 头")
            raise ApiError(ErrorCode.FORBIDDEN, "CSRF 校验失败", http_status=403)

    # 3) 真实校验签名与 exp（密钥已在第 1 步确保存在，validate_token 会做 HMAC 校验）
    try:
        identity = validate_token(token)
    except WsAuthError as exc:
        # 只回显失败原因，绝不回显 Token 明文
        logger.warning("语音接口鉴权失败：%s", exc)
        raise ApiError(ErrorCode.UNAUTHORIZED, "未登录或 Token 失效", http_status=401) from exc

    # 4) 吊销状态回查（#1）：登出/改密/重置/踢出/禁用必须立即失效，异常 fail-closed
    try:
        active = await auth_session.verify_active_session(identity.user_id, token)
    except auth_session.SessionCheckError as exc:
        logger.warning("语音接口鉴权失败：登录态回查服务不可用")
        raise ApiError(
            ErrorCode.INTERNAL_ERROR, "登录态校验服务不可用", http_status=503
        ) from exc
    if not active:
        logger.warning("语音接口鉴权失败：登录态已失效（已登出/改密/过期/禁用）")
        raise ApiError(ErrorCode.UNAUTHORIZED, "未登录或 Token 失效", http_status=401)

    logger.debug("语音接口鉴权通过：user_id=%s", identity.user_id)
    return identity


router = APIRouter(
    prefix="/api/v1/voice",
    tags=["voice"],
    dependencies=[Depends(require_jwt_user)],
)


@router.post(
    "/asr",
    response_model=VoiceAsrResponse,
    summary="语音识别（一次完整录音 → 文本，D31 整段上传）",
)
async def recognize_speech(payload: VoiceAsrRequest) -> VoiceAsrResponse:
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
    return result


@router.post(
    "/tts",
    response_model=VoiceTtsResponse,
    summary="语音合成（文本 → 音频）",
)
async def synthesize_speech(payload: VoiceTtsRequest) -> VoiceTtsResponse:
    """把文本合成为可播放音频。

    具体通道由 ``TTS_PROVIDER`` 决定：``bailian`` 走 DashScope
    ``HttpSpeechSynthesizer``；``breeze`` 走本地 Breeze-TTS-2.cpp（克隆音色 +
    原生 MP3）。失败一律由 service 层转成可读 ``ApiError``，不静默降级。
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
    return result


# ---------------------------------------------------------------------------
# 全局唤醒回落（2026-10-28）：把 Redis 里的最近一次唤醒指令交给前端轮询取走
# ---------------------------------------------------------------------------
@router.get(
    "/wake/last",
    response_model=Optional[WakeLastResponse],
    summary="取走最近一次全局唤醒指令（无新数据返回 null）",
)
async def get_last_wake(
    since: Annotated[
        Optional[int],
        Query(ge=0, description="上次取走的唤醒时间戳（Unix 秒）；省略时视为 0"),
    ] = None,
    identity: JwtIdentity = Depends(require_jwt_user),
) -> Optional[WakeLastResponse]:
    """读取 ``verbot:wake:last`` 并**取走**（同一 ``since`` 重复轮询不会重复返回）。

    实现约束（2026-10-28 真机踩过）：
    - 必须用 uvicorn 进程内的 Redis 单例 ``state.get_redis()``；每次请求 new
      ``WakeController`` 会按当前事件循环自建客户端，连接会漏；
    - 无记录 / 记录 ``at <= since`` → HTTP 200 + ``null``（**不用 204**，前端 axios
      处理更统一）；
    - 取走即消费，只靠契约里已定义的 ``verbot:wake:last``，不新增 Redis 键；
      并发取走由 ``DELETE`` 的返回值裁决，只有一个请求能拿到同一条记录。
    """
    redis = core_state.get_redis()
    try:
        raw = await redis.get(LAST_KEY)
    except Exception as exc:  # noqa: BLE001 - Redis 故障不能伪装成「没有新数据」
        logger.error("读取唤醒指令失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc

    if not raw:
        return None
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("唤醒指令内容不是合法 JSON，已忽略")
        return None
    if not isinstance(payload, dict):
        logger.warning("唤醒指令内容不是对象，已忽略")
        return None
    # 安全修复 #5：唤醒指令按 user_id 归属；非本用户轮询直接返回 null 且不消费记录
    try:
        owner_id = int(payload.get("user_id") or 0)
    except (TypeError, ValueError):
        owner_id = 0
    if owner_id <= 0 or owner_id != int(identity.user_id):
        return None
    try:
        at = int(payload.get("at") or 0)
    except (TypeError, ValueError):
        at = 0

    if since is not None and at <= since:
        return None

    taken = await redis.delete(LAST_KEY)
    if not taken:
        # 并发：另一个轮询已经先取走
        return None
    logger.info("前端取走唤醒指令：at=%s len=%d", at, len(str(payload.get("text") or "")))
    return WakeLastResponse(**payload)


def _wake_redis():
    """取 FastAPI 进程内的 Redis 单例（所有唤醒路由统一入口，便于测试 monkeypatch）。"""
    return core_state.get_redis()


@router.get(
    "/wake/pending",
    response_model=WakeQueueResponse,
    summary="列出当前用户尚未消费（pending / claimed）的唤醒指令",
)
async def list_wake_pending(
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakeQueueResponse:
    redis = _wake_redis()
    uid = int(identity.user_id)
    try:
        items = await wake_arb.list_pending_items(redis, uid)
    except Exception as exc:  # noqa: BLE001
        logger.error("读取唤醒待办队列失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    valid: list[WakeQueueItem] = []
    for item in items:
        try:
            valid.append(WakeQueueItem(**item))
        except Exception:  # noqa: BLE001 - 跳过损坏条目，不阻断其它指令
            logger.warning("跳过格式异常的唤醒队列条目：keys=%s", list(item.keys()))
    return WakeQueueResponse(items=valid, server_time=time.time())


@router.post(
    "/wake/presence",
    response_model=WakePresenceResponse,
    summary="上报语音页在线/可见/监听心跳（驱动无页面 Java 兜底与开关同步）",
)
async def report_wake_presence(
    payload: WakePresenceRequest,
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakePresenceResponse:
    redis = _wake_redis()
    uid = int(identity.user_id)
    data = {
        "listening": bool(payload.listening),
        "visible": bool(payload.visible),
        "voice_page_open": bool(payload.voice_page_open),
        "busy": bool(payload.busy),
        "wake_autosubmit": bool(payload.wake_autosubmit),
        "active_agent_id": payload.active_agent_id,
        "workspace_path": payload.workspace_path,
    }
    try:
        await wake_arb.write_presence(redis, uid, data)
        if payload.wake_enabled is not None:
            await WakeController(redis_client=redis).set_enabled(bool(payload.wake_enabled))
    except Exception as exc:  # noqa: BLE001
        logger.error("写入唤醒前端在线状态失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    return WakePresenceResponse(ok=True, server_time=time.time(), presence_ttl_s=wake_arb.PRESENCE_TTL_S)


@router.post(
    "/wake/claim",
    response_model=WakeClaimResponse,
    summary="原子认领一条待消费唤醒指令（与 Java 兜底互斥）",
)
async def claim_wake_command(
    payload: WakeClaimRequest,
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakeClaimResponse:
    redis = _wake_redis()
    uid = int(identity.user_id)
    try:
        claimed, item = await wake_arb.claim_item(redis, uid, payload.request_id)
    except Exception as exc:  # noqa: BLE001
        logger.error("认领唤醒指令失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    item = item or {}
    return WakeClaimResponse(
        claimed=bool(claimed),
        state=str(item.get("state") or "pending"),
        task_id=item.get("task_id") if isinstance(item.get("task_id"), int) else None,
    )


@router.post(
    "/wake/ack",
    response_model=WakeAckResponse,
    summary="回执唤醒指令消费结果（建单成功写幂等 task_id；失败释放回队列供兜底）",
)
async def ack_wake_command(
    payload: WakeAckRequest,
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakeAckResponse:
    redis = _wake_redis()
    uid = int(identity.user_id)
    try:
        ok, item = await wake_arb.ack_item(
            redis,
            uid,
            payload.request_id,
            ok=payload.ok,
            task_id=payload.task_id,
            state=payload.state,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("回执唤醒指令失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    if not ok or item is None:
        return WakeAckResponse(ok=False, state="missing")
    return WakeAckResponse(ok=True, state=str(item.get("state") or "pending"))


@router.post(
    "/wake/tts-playing",
    response_model=WakeTtsPlayingResponse,
    summary="上报浏览器/前端 TTS 播报状态（守护据此抑制回声误唤醒）",
)
async def report_wake_tts_playing(
    payload: WakeTtsPlayingRequest,
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakeTtsPlayingResponse:
    redis = _wake_redis()
    uid = int(identity.user_id)
    try:
        await wake_arb.write_tts_playing(
            redis,
            uid,
            playing=payload.playing,
            text=payload.text or "",
            duration_ms=payload.duration_ms,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("写入 TTS 播报状态失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    return WakeTtsPlayingResponse(ok=True)


@router.get(
    "/wake/health",
    response_model=WakeHealthResponse,
    summary="唤醒守护运行状态、阶段、配置与指标（设置页/链路诊断用）",
)
async def get_wake_health(
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakeHealthResponse:
    uid = int(identity.user_id)
    cfg = WakeConfig.from_env()
    redis = None
    enabled = False
    mode_override: Optional[str] = None
    presence: dict = {}
    queue_pending = 0
    redis_error = ""
    try:
        redis = _wake_redis()
        ctrl = WakeController(redis_client=redis)
        enabled = await ctrl.is_enabled()
        mode_override = await ctrl.get_mode_override()
        p = await wake_arb.read_presence(redis, uid)
        if isinstance(p, dict):
            presence = p
        queue_pending = len(await wake_arb.list_pending_items(redis, uid))
    except Exception as exc:  # noqa: BLE001 - 诊断接口即使 Redis 故障也要能返回守护文件状态
        redis_error = f"{type(exc).__name__}: {exc}"

    raw: dict = {}
    try:
        from app.wake_cli import DEFAULT_STATE_FILE, _daemon_state, _read_state

        raw = _read_state(DEFAULT_STATE_FILE) or {}
        live = _daemon_state(enabled, raw or None)
    except Exception:  # noqa: BLE001
        raw = {}
        live = {"state": "unknown", "label": "状态未知", "error": ""}

    daemon = {
        "state": live.get("state") if redis_error == "" else (raw.get("state") or "unknown"),
        "state_label": live.get("label", ""),
        "error": redis_error or live.get("error", ""),
        "pid": raw.get("pid"),
        "stage": raw.get("stage") or "passive_listening",
        "wake_mode": raw.get("wake_mode") or cfg.wake_mode,
        "require_vad": raw.get("require_vad", cfg.require_vad),
        "fallback": raw.get("fallback") or fallback_status(),
        "updated_at": raw.get("at"),
        "mode_override": mode_override,
    }
    # 实时收音遥测：根据落盘时间戳现场计算已录时长、最长剩余秒数与静音收口剩余秒数
    import time as _time

    now_ts = _time.time()
    raw_cap = raw.get("capture") if isinstance(raw.get("capture"), dict) else {}
    max_s = float(raw_cap.get("max_s") or cfg.utterance_max_s or 12.0)
    silence_s = float(raw_cap.get("silence_s") or cfg.utterance_silence_s or 0.9)
    started_at = float(raw_cap.get("started_at") or 0.0)
    last_change_at = float(raw_cap.get("last_change_at") or started_at or 0.0)
    cap_active = bool(
        raw_cap.get("active")
        and daemon["state"] == "listening"
        and started_at > 0
        and (now_ts - started_at) < max_s + 5.0
    )
    capture: dict = {"active": False, "stage": raw.get("stage") or "passive_listening"}
    if cap_active:
        elapsed_s = max(0.0, now_ts - started_at)
        partial_txt = str(raw_cap.get("partial_text") or "")
        silence_left = (
            round(max(0.0, silence_s - (now_ts - last_change_at)), 1) if partial_txt else None
        )
        capture = {
            "active": True,
            "stage": str(raw_cap.get("stage") or raw.get("stage") or "wake_confirmed"),
            "started_at": started_at,
            "elapsed_s": round(elapsed_s, 1),
            "max_s": round(max_s, 1),
            "remaining_s": round(max(0.0, max_s - elapsed_s), 1),
            "silence_s": round(silence_s, 2),
            "silence_remaining_s": silence_left,
            "partial_text": partial_txt,
            "in_speech": bool(raw_cap.get("in_speech")),
            "server_now": now_ts,
        }
    daemon["capture"] = capture
    effective_mode = (mode_override or cfg.wake_mode or "asr_fallback").strip().lower()
    config_echo = {
        "wake_mode": effective_mode,
        "env_wake_mode": cfg.wake_mode,
        "require_vad": cfg.require_vad,
        "local_model": cfg.local_model,
        "keywords": list(cfg.kws_keywords or ()),
        "keywords_score": cfg.keywords_score,
        "keywords_threshold": cfg.keywords_threshold,
        "cooldown_s": cfg.cooldown_s,
        "utterance_silence_s": cfg.utterance_silence_s,
        "utterance_max_s": cfg.utterance_max_s,
        "ack_delay_s": cfg.ack_delay_s,
        "user_id_configured": bool(cfg.user_id or uid),
    }
    metrics = raw.get("metrics") if isinstance(raw.get("metrics"), dict) else {}
    return WakeHealthResponse(
        enabled=bool(enabled),
        state=str(daemon["state"]),
        daemon=daemon,
        presence=presence,
        queue_pending=queue_pending,
        config=config_echo,
        metrics=metrics or {},
        capture=capture,
    )


@router.post(
    "/wake/mode",
    response_model=WakeModeResponse,
    summary="运行时切换唤醒模式（local_kws / asr_fallback / disabled）",
)
async def set_wake_mode(
    payload: WakeModeRequest,
    identity: JwtIdentity = Depends(require_jwt_user),
) -> WakeModeResponse:
    """写 Redis 覆盖键，守护监督循环每 2 秒读取并热切换，不必改 .env 或手动重启。"""
    mode = (payload.mode or "").strip().lower()
    if mode and mode not in ("local_kws", "asr_fallback", "disabled"):
        raise ApiError(ErrorCode.PARAM_INVALID, "非法唤醒模式（可选 local_kws / asr_fallback / disabled）", http_status=400)
    redis = _wake_redis()
    try:
        ctrl = WakeController(redis_client=redis)
        await ctrl.set_mode_override(mode or None)
        effective = mode or cfg_env_mode()
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.error("写入唤醒模式失败：%s", type(exc).__name__)
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    return WakeModeResponse(ok=True, mode=effective, override=mode or None)


def cfg_env_mode() -> str:
    return str(getattr(settings, "verbot_wake_mode", "asr_fallback") or "asr_fallback").strip().lower()


# ---------------------------------------------------------------------------
# P2 流式语音识别端点（契约 contracts/ws/events.md §5.7，ADR D31 / D42）
# ---------------------------------------------------------------------------
# 路径必须是 ``/ws/voice_stream``（**无** ``/api/v1/voice`` 前缀），故单列一个 router。
voice_ws_router = APIRouter(tags=["voice"])

#: VAD 处理缓冲上限（字节）。超出即丢弃，避免超大帧在事件循环里长时间阻塞。
_MAX_VAD_BUFFER_BYTES = 256 * 1024
#: 单条消息内最多处理的 VAD 帧数（余量留到下一条消息）。
_MAX_VAD_FRAMES_PER_MESSAGE = 64


async def _safe_send(websocket: WebSocket, payload: dict) -> None:
    """发送 JSON，连接已断开时静默返回（不抛给主链路）。"""
    try:
        await websocket.send_json(payload)
    except (RuntimeError, ConnectionError):
        logger.debug("流式语音发送失败（连接已关闭）")


async def _forward_events(websocket: WebSocket, session: asr.StreamingAsrSession) -> None:
    """把会话事件队列转发给客户端（独立任务，避免与接收循环互相阻塞）。"""
    try:
        while True:
            event = await session.events.get()
            await websocket.send_json(event)
    except asyncio.CancelledError:
        raise
    except (RuntimeError, ConnectionError):
        logger.debug("流式语音事件转发终止（连接已关闭）")


def _feed_vad(session: asr.StreamingAsrSession, buffer: bytearray, vad) -> bool:  # noqa: ANN001
    """把缓冲里的完整帧喂给 VAD；返回**是否检测到静音断句**。

    VAD 不可用时直接返回 ``False``（静默降级为松键 ``commit``，不阻塞主链路）。
    """
    if not vad.available():
        buffer.clear()
        return False

    frame_bytes = asr.STREAM_FRAME_BYTES
    speech_end = False
    processed = 0
    while len(buffer) >= frame_bytes and processed < _MAX_VAD_FRAMES_PER_MESSAGE:
        frame = np.frombuffer(bytes(buffer[:frame_bytes]), dtype=np.int16)
        del buffer[:frame_bytes]
        processed += 1
        if vad.process(frame).speech_end:
            speech_end = True
    if len(buffer) > _MAX_VAD_BUFFER_BYTES:
        logger.warning("流式语音缓冲超过上限，丢弃积压：%d 字节", len(buffer))
        buffer.clear()
    return speech_end


async def _receive_loop(websocket: WebSocket, session: asr.StreamingAsrSession, vad) -> None:  # noqa: ANN001
    """接收循环：二进制帧 = PCM 音频；文本帧 = ``commit`` / ``close``。"""
    buffer = bytearray()
    while True:
        message = await websocket.receive()
        if message.get("type") == "websocket.disconnect":
            return

        data = message.get("bytes")
        if data is not None:
            await session.push_audio_chunk(data)
            buffer.extend(data)
            # VAD 是 CPU 推理（numpy + onnxruntime）：移出事件循环，避免阻塞其他连接。
            if await asyncio.to_thread(_feed_vad, session, buffer, vad):
                logger.info("VAD 静音断句，自动 commit：session_id=%s", session.session_id)
                await session.commit()
            continue

        raw_text = message.get("text")
        if raw_text is None:
            continue
        try:
            frame = parse_upstream_frame(raw_text)
        except UpstreamFrameError as exc:
            logger.warning("流式语音收到非法上行帧（已忽略）：%s", exc)
            continue

        if frame.type == UPSTREAM_COMMIT:
            await session.commit()
        elif frame.type == UPSTREAM_CLOSE:
            return


@voice_ws_router.websocket("/ws/voice_stream")
async def voice_stream_endpoint(websocket: WebSocket) -> None:
    """P2 流式语音识别：``/ws/voice_stream?token={JWT}``（契约 §5.7）。

    与 ``ws/agent_status`` **分离**（避免状态推送与音频流互相阻塞），
    但鉴权与它**同一套**（Origin 白名单 + JWT 签名/``exp``，见 §5.7.3 第 3 条）。

    - 上行：二进制帧 = ``pcm_16bit_16khz_mono`` 音频分片；文本帧 = ``commit`` / ``close``；
    - 下行：``asr_partial`` / ``asr_final`` / ``asr_error``；
    - 断句：silero-VAD 检测到静音自动 ``commit``；**VAD 不可用时静默降级为松键 ``commit``**。
    """
    # 1) Origin 校验（防 CSWSH）
    origin = websocket.headers.get("origin")
    if not is_origin_allowed(origin):
        logger.warning("流式语音连接被拒：Origin 不在白名单（origin=%r）", origin)
        await websocket.close(code=ws_status.WS_1008_POLICY_VIOLATION, reason="origin not allowed")
        return

    # 2) 鉴权（#2）：优先独立语音短票 scope=voice_stream（一次性）；旧 ?token= 默认禁用
    ticket = websocket.query_params.get("ticket")
    token = websocket.query_params.get("token")
    try:
        if ticket:
            identity = validate_ws_ticket(
                ticket, origin=origin, expected_scope=VOICE_TICKET_SCOPE
            )
            # 与 ws/agent_status 同一套 Redis SET NX EX 一次性消费
            remaining_ttl = max(1, int(identity.expires_at - time.time()) + 1)
            if not await consume_ticket_jti(identity.jti, ttl_seconds=remaining_ttl):
                raise WsAuthError("ticket 已被使用")
            user_id = identity.user_id
        elif token:
            if not bool(getattr(settings, "voice_stream_allow_jwt_query", False)):
                raise WsAuthError("旧 token 查询参数已禁用，请使用 ticket")
            legacy = validate_token(token)
            try:
                active = await auth_session.verify_active_session(legacy.user_id, token)
            except auth_session.SessionCheckError as exc:
                raise WsAuthError("登录态校验服务不可用") from exc
            if not active:
                raise WsAuthError("登录态已失效")
            user_id = legacy.user_id
        else:
            raise WsAuthError("缺少 ticket 查询参数")
    except WsAuthError as exc:
        logger.warning("流式语音连接被拒：%s", exc)
        await websocket.close(code=ws_status.WS_1008_POLICY_VIOLATION, reason=str(exc))
        return

    # 3) 接受连接并建立会话
    await websocket.accept()
    session_id = websocket.query_params.get("session_id") or uuid.uuid4().hex
    language = websocket.query_params.get("language")
    session = asr.StreamingAsrSession(language=language, session_id=session_id)
    # 每个连接持有独立 VAD state（共享进程内 ONNX 会话）；避免并发会话互相 reset。
    vad = get_vad().new_stream()
    vad.reset()

    logger.info(
        "流式语音会话开始：user_id=%s session_id=%s vad_available=%s",
        user_id,
        session_id,
        vad.available(),
    )

    sender = asyncio.create_task(_forward_events(websocket, session))
    try:
        try:
            await session.open()
        except ApiError as exc:
            # 上游不可用：回一条 asr_error 后结束（不抛给客户端堆栈）
            logger.warning("流式语音会话建立失败：%s", exc.message)
            await _safe_send(websocket, build_asr_error(session_id, exc.code, exc.message))
            return
        await _receive_loop(websocket, session, vad)
    except Exception:  # noqa: BLE001 - 连接异常统一清理，不回显堆栈
        logger.debug("流式语音会话异常退出", exc_info=True)
    finally:
        sender.cancel()
        try:
            await sender
        except asyncio.CancelledError:
            pass
        await session.close()
        logger.info("流式语音会话结束：user_id=%s session_id=%s", user_id, session_id)


__all__ = ["require_jwt_user", "router", "voice_ws_router"]
