"""本文件用途
------------
Verbot 唯一的 WebSocket 端点：``/ws/agent_status``。

依据契约
--------
- ``contracts/ws/events.md``（唯一真源）
  - §1 端点唯一且归属 Python(:8000)，路径段 ``agent_status`` 为 snake_case
  - §2 连接与鉴权：``token`` 走**查询参数**；校验 ``Origin`` 头（防 CSWSH）；
    心跳 **30 秒**，服务端发 ping、客户端回 pong
  - §3 消息格式 ``{ "type", "timestamp", "data" }``（由 app/schemas/ws_events.py 生成）
  - §6 断线重连指数退避（前端职责，常量见 ws_events.RECONNECT_BACKOFF_MS）
- ``doc/架构决策记录.md`` §3（端口/数据流）、``contracts/ws/events.md`` §1–§5（WebSocket 事件）、§2（WS 校验 Origin + JWT）

主要责任模块
------------
routers 层；连接管理器 ``ConnectionManager`` 供 core/services 层推送事件复用。

硬约束实现清单（contracts/ws/events.md §2 + 本次任务要求）
------------------------------------------------------
1. **token 查询参数校验**：缺失/格式非法/过期/无用户标识 → 以 1008 关闭。
2. **Origin 头校验**：默认仅放行 ``http://localhost:5175`` 与 ``http://127.0.0.1:5175``。
3. **30 秒心跳**：服务端每 30s 发 ping；超过 2 个周期未收到客户端帧则判定失联并关闭。
4. **V2-A3 流归属**：发给具体用户的消息若信封流为进程级兜底 ``global``，
   ``_send_many`` 在发送前改写为 ``user:{user_id}`` 并重新分配 seq（不加锁地跨用户共享
   seq 会让前端误判缺口）；task/session 流原样透传，鉴权与心跳语义不变。

关于 JWT 校验范围（重要）
-------------------------
doc/架构决策记录.md §5 边界铁律 3 规定「Python 不做身份认证，信任 Java 传入的 user_id」；
``contracts/ws/events.md`` §2 规定 Python 侧「仅校验 JWT 有效性，不重复做登录鉴权」。
本模块校验 JWT 的结构、有效期、签名并解析出 ``user_id``：

- **签名校验（fail-closed）**：按 ``header.alg`` 做真实 HMAC 校验
  （HS256/HS384/HS512，``hmac.compare_digest`` 常量时间比较）；密钥经
  ``settings.require_jwt_secret()`` 强制要求存在，**未配置时直接拒绝连接**，
  绝不退化为「只校验结构」（对齐 ``app/routers/voice.py::require_jwt_user``）。
- **算法白名单**：拒绝 ``alg=none``；非 HMAC 算法（RS256 等）当前不支持。
- **过期校验**：``exp`` 已过则拒绝。
- **身份解析**：从 ``user_id`` / ``userId`` / ``uid`` / ``sub`` / ``loginId`` 等
  claim 中解析出 ``user_id``，无法解析则拒绝。

依赖 SaToken（Java 端）签发与密钥约定：SaToken 默认 HS256 + base64url，
签名格式遵循 RFC 7519 标准 JWT，本模块据此校验。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import APIRouter, WebSocket
from starlette import status as ws_status
from starlette.websockets import WebSocketState

from app.core.config import settings
from app.schemas.ws_events import (
    HEARTBEAT_INTERVAL_SECONDS,
    WsControlType,
    build_ping,
    stamp_user_stream,
    utc_now_iso8601_ms,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ws"])

#: 心跳失联阈值：连续 2 个心跳周期没收到客户端帧即判定断线
HEARTBEAT_TIMEOUT_SECONDS = HEARTBEAT_INTERVAL_SECONDS * 2

#: 默认放行的 Origin（本地开发：Vue 开发服务器；2026-10-23 由 5173 迁至 5175）
DEFAULT_ALLOWED_ORIGINS: tuple[str, ...] = (
    "http://localhost:5175",
    "http://127.0.0.1:5175",
)

#: JWT 中可能承载 user_id 的 claim 名（Sa-Token / 常见 JWT 实现差异，逐一兼容）
_USER_ID_CLAIMS: tuple[str, ...] = (
    "user_id",
    "userId",
    "uid",
    "sub",
    "loginId",
    "login_id",
    "id",
)


# ---------------------------------------------------------------------------
# 鉴权异常与 JWT 解析
# ---------------------------------------------------------------------------


class WsAuthError(Exception):
    """WebSocket 鉴权失败（消息面向客户端，严禁包含 Token 明文）。"""


@dataclass(frozen=True)
class JwtIdentity:
    """校验通过后的连接身份。"""

    user_id: int
    claims: dict[str, Any]
    raw_token: str


def _b64url_decode(segment: str) -> bytes:
    """解码 JWT 的 base64url 段（自动补齐 padding）。"""
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def decode_jwt_claims(token: str) -> dict[str, Any]:
    """解析 JWT 的 payload（**不校验签名**，仅低层 helper）。

    警告：本函数不校验签名，仅供低层调试/兼容入口使用；正式校验必须走
    ``validate_token``。保留本函数是为了 ``__all__`` 的兼容性。
    """
    parts = token.split(".")
    if len(parts) != 3:
        raise WsAuthError("token 格式非法")
    header_segment, payload_segment, _signature = parts
    try:
        header = json.loads(_b64url_decode(header_segment))
        payload = json.loads(_b64url_decode(payload_segment))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise WsAuthError("token 无法解析") from exc
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise WsAuthError("token 载荷非法")
    return payload


#: 当前支持的 HMAC 算法 → hashlib 构造器映射（RS256 等非对称算法当前不支持）
_HMAC_ALGS: dict[str, Any] = {
    "HS256": hashlib.sha256,
    "HS384": hashlib.sha384,
    "HS512": hashlib.sha512,
}


def _verify_signature(
    header_segment: str,
    payload_segment: str,
    signature_segment: str,
    header: dict[str, Any],
) -> None:
    """校验 JWT 签名（HS256/HS384/HS512，fail-closed）。

    密钥经 ``settings.require_jwt_secret()`` **强制要求存在**；未配置时直接拒绝
    （抛 ``WsAuthError``），**绝不**退化为「只校验结构并放行」——这是 P1 安全缺口
    的修复点，语义对齐 ``app/routers/voice.py::require_jwt_user``。

    Raises:
        WsAuthError: ``JWT_SECRET`` 未配置 / ``alg=none`` / 算法不支持 /
            签名段非法 / 签名校验失败。
    """
    alg = header.get("alg")

    if alg is None or str(alg).lower() == "none":
        # alg=none 永远拒绝（无签名 JWT 不可信）
        raise WsAuthError("token 不允许 alg=none")

    # fail-closed：密钥缺失不得跳过签名校验，直接拒绝连接
    try:
        secret = settings.require_jwt_secret()
    except RuntimeError as exc:
        logger.error("WebSocket 鉴权失败：JWT_SECRET 未配置（不得跳过签名校验）")
        raise WsAuthError("服务端未配置 JWT 签名密钥") from exc

    if alg not in _HMAC_ALGS:
        raise WsAuthError(f"token 算法不支持：{alg}")

    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    expected_sig = hmac.new(
        secret.encode("utf-8"),
        signing_input,
        _HMAC_ALGS[alg],
    ).digest()

    try:
        actual_sig = _b64url_decode(signature_segment)
    except (binascii.Error, ValueError) as exc:
        raise WsAuthError("token 签名段非法") from exc

    if not hmac.compare_digest(expected_sig, actual_sig):
        raise WsAuthError("token 签名校验失败")


def _extract_user_id(claims: dict[str, Any]) -> int:
    """从 claims 中解析 user_id；无法解析时抛出 WsAuthError。"""
    for key in _USER_ID_CLAIMS:
        if key in claims and claims[key] is not None:
            value = claims[key]
            try:
                return int(value)
            except (TypeError, ValueError) as exc:
                raise WsAuthError("token 用户标识非法") from exc
    raise WsAuthError("token 缺少用户标识")


def validate_token(token: Optional[str], *, now: Optional[float] = None) -> JwtIdentity:
    """校验连接 URL 的 ``token`` 查询参数，返回连接身份。

    流程：解析三段 → 校验签名（fail-closed，密钥缺失即拒绝）→ 校验 exp → 解析 user_id。
    签名校验的具体行为见 ``_verify_signature``。

    Args:
        token: 查询参数中的 JWT 字符串。
        now: 当前 Unix 秒；仅供测试注入。

    Raises:
        WsAuthError: 缺失、格式非法、密钥未配置、签名校验失败、已过期或缺少用户标识。
    """
    if token is None or not token.strip():
        raise WsAuthError("缺少 token 查询参数")

    token = token.strip()

    parts = token.split(".")
    if len(parts) != 3:
        raise WsAuthError("token 格式非法")
    header_segment, payload_segment, signature_segment = parts
    try:
        header = json.loads(_b64url_decode(header_segment))
        payload = json.loads(_b64url_decode(payload_segment))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise WsAuthError("token 无法解析") from exc
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise WsAuthError("token 载荷非法")

    _verify_signature(header_segment, payload_segment, signature_segment, header)

    exp = payload.get("exp")
    if exp is not None:
        try:
            exp_seconds = int(exp)
        except (TypeError, ValueError) as exc:
            raise WsAuthError("token exp 非法") from exc
        current = time.time() if now is None else now
        if exp_seconds <= current:
            raise WsAuthError("token 已过期")

    user_id = _extract_user_id(payload)
    return JwtIdentity(user_id=user_id, claims=payload, raw_token=token)


# ---------------------------------------------------------------------------
# Origin 校验（防 CSWSH）
# ---------------------------------------------------------------------------


def _allowed_origins() -> frozenset[str]:
    """放行 Origin 集合。

    默认取 ``DEFAULT_ALLOWED_ORIGINS``；可用环境变量 ``WS_ALLOWED_ORIGINS``
    （逗号分隔）覆盖。TODO(P1)：正式方案应迁入 ``app/core/config.py`` 的 Settings，
    但该文件已存在且禁止改写，故暂以环境变量承载。
    """
    raw = os.getenv("WS_ALLOWED_ORIGINS", "").strip()
    if raw:
        return frozenset(item.strip() for item in raw.split(",") if item.strip())
    return frozenset(DEFAULT_ALLOWED_ORIGINS)


def _allow_missing_origin() -> bool:
    """是否放行缺失 Origin 的连接。

    浏览器发起 WebSocket 一定携带 Origin，因此默认**不放行**缺失 Origin 的连接，
    以满足「校验 Origin 头（防 CSWSH）」的要求。
    非浏览器客户端（如 pytest、桌面端调试）可设 ``WS_ALLOW_MISSING_ORIGIN=true`` 放行。
    """
    return os.getenv("WS_ALLOW_MISSING_ORIGIN", "").strip().lower() in {"1", "true", "yes", "on"}


def is_origin_allowed(origin: Optional[str]) -> bool:
    """校验单个 Origin 值是否放行。"""
    if origin is None or not origin.strip():
        return _allow_missing_origin()
    normalized = origin.strip().rstrip("/")
    return normalized in _allowed_origins()


# ---------------------------------------------------------------------------
# 连接管理器
# ---------------------------------------------------------------------------


class ConnectionManager:
    """按 ``user_id`` 维护 WebSocket 连接，供 Agent 运行时推送实时事件。

    身份来源为 Java 已校验的 JWT（Python 信任 Java，doc/架构决策记录.md §5 铁律 3）。
    """

    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, user_id: int, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.setdefault(user_id, set()).add(websocket)

    async def disconnect(self, user_id: int, websocket: WebSocket) -> None:
        async with self._lock:
            sockets = self._connections.get(user_id)
            if not sockets:
                return
            sockets.discard(websocket)
            if not sockets:
                self._connections.pop(user_id, None)

    async def send_to_user(self, user_id: int, message: dict[str, Any]) -> int:
        """向指定用户的全部在线连接推送一条消息，返回成功发送的连接数。"""
        async with self._lock:
            sockets = list(self._connections.get(user_id, ()))
        return await self._send_many(user_id, sockets, message)

    async def broadcast(self, message: dict[str, Any]) -> int:
        """向所有在线连接推送（用于系统级通知）。"""
        async with self._lock:
            snapshot = [(uid, list(socks)) for uid, socks in self._connections.items()]
        sent = 0
        for user_id, sockets in snapshot:
            sent += await self._send_many(user_id, sockets, message)
        return sent

    async def _send_many(self, user_id: int, sockets: list[WebSocket], message: dict[str, Any]) -> int:
        # V2-A3：无 task/session 归属的事件（信封 stream_id=global）按用户分流出站，
        # 避免多个用户共享进程级 global seq 流导致前端误判「跳号」。
        message = stamp_user_stream(message, user_id)
        sent = 0
        dead: list[WebSocket] = []
        for websocket in sockets:
            if websocket.client_state != WebSocketState.CONNECTED:
                dead.append(websocket)
                continue
            try:
                await websocket.send_json(message)
                sent += 1
            except (RuntimeError, ConnectionError):
                dead.append(websocket)
        for websocket in dead:
            await self.disconnect(user_id, websocket)
        return sent

    async def close_all(self) -> None:
        """关闭全部连接（应用关闭时调用）。"""
        async with self._lock:
            snapshot = [(uid, list(socks)) for uid, socks in self._connections.items()]
            self._connections.clear()
        for _user_id, sockets in snapshot:
            for websocket in sockets:
                if websocket.client_state == WebSocketState.CONNECTED:
                    try:
                        await websocket.close(code=ws_status.WS_1001_GOING_AWAY)
                    except (RuntimeError, ConnectionError):
                        pass

    @property
    def connection_count(self) -> int:
        return sum(len(socks) for socks in self._connections.values())

    @property
    def user_count(self) -> int:
        return len(self._connections)


#: 进程内单例连接管理器
_manager = ConnectionManager()


def get_connection_manager() -> ConnectionManager:
    """获取进程内连接管理器（供 core/services 层推送事件使用）。"""
    return _manager


# ---------------------------------------------------------------------------
# 连接状态与心跳
# ---------------------------------------------------------------------------


@dataclass
class _ClientState:
    """单个连接的心跳状态。"""

    last_seen: float
    pong_count: int = 0


async def _heartbeat_loop(websocket: WebSocket, state: _ClientState) -> None:
    """服务端心跳：每 30s 发一次 ping，超时未收到客户端帧则关闭连接。

    contracts/ws/events.md §2：心跳 30 秒，服务端发送 ping，客户端需回复 pong。
    """
    try:
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
            if websocket.client_state != WebSocketState.CONNECTED:
                return
            try:
                await websocket.send_json(build_ping())
            except (RuntimeError, ConnectionError):
                return
            if time.monotonic() - state.last_seen > HEARTBEAT_TIMEOUT_SECONDS:
                logger.info("WebSocket 心跳超时，主动关闭连接（pong 次数=%d）", state.pong_count)
                try:
                    await websocket.close(
                        code=ws_status.WS_1001_GOING_AWAY,
                        reason="heartbeat timeout",
                    )
                except (RuntimeError, ConnectionError):
                    pass
                return
    except asyncio.CancelledError:
        raise


def _handle_client_frame(raw_text: str, state: _ClientState) -> None:
    """处理客户端控制帧：识别 pong（业务上行不定义，心跳为唯一上行控制帧）。"""
    try:
        payload = json.loads(raw_text)
    except ValueError:
        logger.debug("忽略无法解析的客户端 WebSocket 帧")
        return
    if isinstance(payload, dict) and payload.get("type") == WsControlType.PONG.value:
        state.pong_count += 1


# ---------------------------------------------------------------------------
# 端点
# ---------------------------------------------------------------------------


@router.websocket("/ws/agent_status")
async def agent_status_endpoint(websocket: WebSocket) -> None:
    """唯一 WebSocket 端点：``/ws/agent_status?token={JWT}``。

    连接建立前依次执行 Origin 校验与 token 校验（contracts/ws/events.md §2），
    任一失败即以 1008（Policy Violation）关闭，不进入连接管理器。
    """
    origin = websocket.headers.get("origin")

    # 1) Origin 校验（防 CSWSH）
    if not is_origin_allowed(origin):
        logger.warning("WebSocket 连接被拒：Origin 不在白名单（origin=%r）", origin)
        await websocket.close(
            code=ws_status.WS_1008_POLICY_VIOLATION,
            reason="origin not allowed",
        )
        return

    # 2) token 查询参数校验（注意：日志中绝不打印 token 明文）
    token = websocket.query_params.get("token")
    try:
        identity = validate_token(token)
    except WsAuthError as exc:
        logger.warning("WebSocket 连接被拒：%s", exc)
        await websocket.close(
            code=ws_status.WS_1008_POLICY_VIOLATION,
            reason=str(exc),
        )
        return

    # 3) 接受连接并登记
    await websocket.accept()
    await _manager.connect(identity.user_id, websocket)
    logger.info(
        "WebSocket 已连接：user_id=%s，当前连接数=%d",
        identity.user_id,
        _manager.connection_count,
    )

    state = _ClientState(last_seen=time.monotonic())
    heartbeat_task = asyncio.create_task(_heartbeat_loop(websocket, state))

    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            state.last_seen = time.monotonic()
            raw_text = message.get("text")
            if raw_text is not None:
                _handle_client_frame(raw_text, state)
    except Exception:  # noqa: BLE001 - 连接异常统一在 finally 中清理，不向客户端回显堆栈
        logger.debug("WebSocket 接收循环异常退出", exc_info=True)
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
        await _manager.disconnect(identity.user_id, websocket)
        logger.info(
            "WebSocket 已断开：user_id=%s，当前连接数=%d",
            identity.user_id,
            _manager.connection_count,
        )


__all__ = [
    "ConnectionManager",
    "DEFAULT_ALLOWED_ORIGINS",
    "HEARTBEAT_TIMEOUT_SECONDS",
    "JwtIdentity",
    "WsAuthError",
    "agent_status_endpoint",
    "decode_jwt_claims",
    "get_connection_manager",
    "is_origin_allowed",
    "router",
    "utc_now_iso8601_ms",
    "validate_token",
]