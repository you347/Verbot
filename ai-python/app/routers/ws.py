"""本文件用途
------------
Verbot 唯一的 WebSocket 端点：``/ws/agent_status``。

依据契约
--------
- ``contracts/ws/events.md``（唯一真源）
  - §1 端点唯一且归属 Python(:8000)，路径段 ``agent_status`` 为 snake_case
  - §2 连接与鉴权：V2-A6 起连接 URL 使用短期一次性 ``ticket``（由 Java
    ``POST /api/v1/ws-ticket`` 签发）；旧 ``token`` 查询参数默认拒绝，仅
    ``WS_ALLOW_JWT_QUERY=true`` 迁移窗口临时放行；校验 ``Origin`` 头（防 CSWSH）；
    心跳 **30 秒**，服务端发 ping、客户端回 pong
  - §3 消息格式 ``{ "type", "timestamp", "data" }``（由 app/schemas/ws_events.py 生成）
  - §6 断线重连指数退避（前端职责，常量见 ws_events.RECONNECT_BACKOFF_MS）
- ``doc/架构决策记录.md`` §3（端口/数据流）、``contracts/ws/events.md`` §1–§5（WebSocket 事件）、§2（WS 校验 Origin + ticket/JWT）

主要责任模块
------------
routers 层；连接管理器 ``ConnectionManager`` 供 core/services 层推送事件复用。

硬约束实现清单（contracts/ws/events.md §2 + V2-A6 卡）
------------------------------------------------------
1. **Origin 校验最先执行**：默认仅放行 ``http://localhost:5175`` 与 ``http://127.0.0.1:5175``。
2. **ticket 校验**：验签（HS256，共享 ``JWT_SECRET``）→ scope=ws / exp / user_id / jti →
   Redis ``SET NX EX`` 原子消费 jti（一次性）。失败一律 1008，客户端只看到通用原因。
3. **旧 token 迁移开关**：``settings.ws_allow_jwt_query`` 默认 False；仅显式 True 时
   保留旧 JWT 查询参数校验路径（报告标注为临时降级）。
4. **30 秒心跳**：服务端每 30s 发 ping；超过 2 个周期未收到客户端帧则判定失联并关闭。
5. **V2-A3 流归属**：发给具体用户的消息若信封流为进程级兜底 ``global``，
   ``_send_many`` 在发送前改写为 ``user:{user_id}`` 并重新分配 seq（不加锁地跨用户共享
   seq 会让前端误判缺口）；task/session 流原样透传，鉴权与心跳语义不变。
6. **日志脱敏**：日志只记 user_id/结果/原因类别，不打印 ticket/JWT/完整 query。

关于 JWT / ticket 校验范围（重要）
-----------------------------------
doc/架构决策记录.md §5 边界铁律 3 规定「Python 不做身份认证，信任 Java 传入的 user_id」；
``contracts/ws/events.md`` §2 规定 Python 侧「仅校验凭证有效性，不重复做登录鉴权」。
本模块校验 ticket（或迁移期 JWT）的结构、有效期、签名并解析出 ``user_id``：

- **ticket（V2-A6，默认路径）**：Java 用共享 ``JWT_SECRET`` 签 HS256，claims 含
  ``scope=ws``、``user_id``、``jti``、``iat``、``exp``（≤60s）与可选 ``origin``。
  Python 验签后校验 scope/exp/时长/Origin，再用 Redis ``SET NX EX`` 原子消费 ``jti``；
  同一 ticket 只能成功一次。Redis 不可用时 **fail-closed**（1008）。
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
from app.core.metrics import dec_ws_connections, inc_ws_connections
from app.core.state import get_redis
from app.core.ws_bus import get_ws_event_bus, parse_resume_param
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

#: WebSocket ticket 的作用域与硬 TTL 上限（V2-A6）
WS_TICKET_SCOPE = "ws"
WS_TICKET_MAX_TTL_SECONDS = 60
#: ticket 校验允许的时钟偏差（秒）：只用于「exp - now」上限判断，不放宽一次性/签名
WS_TICKET_CLOCK_SKEW_SECONDS = 5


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


@dataclass(frozen=True)
class WsTicketIdentity:
    """校验通过后的 ticket 身份（**不携带 ticket 原文**，避免误入日志）。"""

    user_id: int
    jti: str
    expires_at: float
    origin: Optional[str]
    claims: dict[str, Any]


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


def _decode_verified_claims(token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """解析三段式凭证并校验 HMAC 签名，返回 ``(header, payload)``。

    仅供 ``validate_token`` / ``validate_ws_ticket`` 复用，保证两条路径只有一套
    JWT 解析与 fail-closed 验签逻辑（不新增第二套 JWT 实现）。
    """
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
    return header, payload


def validate_token(token: Optional[str], *, now: Optional[float] = None) -> JwtIdentity:
    """校验连接 URL 的 ``token`` 查询参数，返回连接身份。

    V2-A6 起这是**迁移窗口的旧路径**：仅 ``settings.ws_allow_jwt_query=True`` 时由端点调用。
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
    _header, payload = _decode_verified_claims(token)

    exp = payload.get("exp")
    if exp is None:
        # 安全修复 #1：Java 签发已带 exp；缺失 exp 的 token 必须拒绝，绝不视为永久有效
        raise WsAuthError("token 缺少有效期")
    try:
        exp_seconds = int(exp)
    except (TypeError, ValueError) as exc:
        raise WsAuthError("token exp 非法") from exc
    current = time.time() if now is None else now
    if exp_seconds <= current:
        raise WsAuthError("token 已过期")

    user_id = _extract_user_id(payload)
    return JwtIdentity(user_id=user_id, claims=payload, raw_token=token)


def _ticket_max_ttl_seconds() -> int:
    """ticket 允许的最长有效期（配置值钳制到 [1, 60]）。"""
    try:
        configured = int(settings.ws_ticket_ttl_seconds)
    except (TypeError, ValueError):
        configured = WS_TICKET_MAX_TTL_SECONDS
    return max(1, min(WS_TICKET_MAX_TTL_SECONDS, configured))


def validate_ws_ticket(
    ticket: Optional[str],
    *,
    origin: Optional[str] = None,
    now: Optional[float] = None,
    expected_scope: str = WS_TICKET_SCOPE,
) -> WsTicketIdentity:
    """校验 Java 签发的短期一次性连接 ticket（V2-A6 默认路径；#2 支持语音 scope）。

    校验项：HS256 签名（共享 ``JWT_SECRET``）→ exp 未过期 → ``scope`` 与
    ``expected_scope`` 一致（默认 ``ws``；语音流用 ``voice_stream`` 不可互换）→
    ``jti`` 非空 → 签发时长 ≤ 配置上限（硬上限 60s）→ ticket 绑定 Origin 时与握手
    Origin 一致 → 解析 ``user_id``。

    **一次性消费不在本函数内做**（需要 Redis）；由端点调用 :func:`consume_ticket_jti`。

    Raises:
        WsAuthError: 缺失、格式/签名非法、密钥未配置、过期、scope/jti/时长/Origin
            不合法或缺少用户标识。消息只含类别，绝不包含 ticket 原文。
    """
    if ticket is None or not ticket.strip():
        raise WsAuthError("缺少 ticket 查询参数")

    # 复用同一套三段式解析 + HMAC fail-closed 验签（不新增第二套 JWT 实现）
    _header, payload = _decode_verified_claims(ticket.strip())

    current = time.time() if now is None else now

    exp = payload.get("exp")
    if exp is None:
        raise WsAuthError("ticket 缺少有效期")
    try:
        expires_at = int(exp)
    except (TypeError, ValueError) as exc:
        raise WsAuthError("ticket exp 非法") from exc
    if expires_at <= current:
        raise WsAuthError("ticket 已过期")

    scope = payload.get("scope")
    if not isinstance(scope, str) or scope.strip() != expected_scope:
        raise WsAuthError("ticket 作用域非法")

    jti = payload.get("jti")
    if not isinstance(jti, str) or not jti.strip():
        raise WsAuthError("ticket 缺少 jti")

    max_ttl = _ticket_max_ttl_seconds()
    # 绝对时长兜底：即使 iat 被写成未来时间，也不接受「从现在起」超过 60s(+偏差) 的 ticket。
    if expires_at - current > max_ttl + WS_TICKET_CLOCK_SKEW_SECONDS:
        raise WsAuthError("ticket 有效期非法")

    iat = payload.get("iat")
    if iat is not None:
        try:
            issued_at = int(iat)
        except (TypeError, ValueError) as exc:
            raise WsAuthError("ticket iat 非法") from exc
        if expires_at - issued_at > max_ttl:
            raise WsAuthError("ticket 有效期非法")
    elif expires_at - current > max_ttl:
        # 缺 iat 时只能按「当前时刻到 exp」判断，避免接受长期凭证
        raise WsAuthError("ticket 有效期非法")

    origin_claim = payload.get("origin")
    if isinstance(origin_claim, str) and origin_claim.strip():
        expected_origin = origin_claim.strip().rstrip("/")
        actual_origin = (origin or "").strip().rstrip("/")
        if actual_origin != expected_origin:
            raise WsAuthError("ticket Origin 不匹配")

    user_id = _extract_user_id(payload)
    return WsTicketIdentity(
        user_id=user_id,
        jti=jti.strip(),
        expires_at=float(expires_at),
        origin=origin_claim.strip() if isinstance(origin_claim, str) and origin_claim.strip() else None,
        claims=payload,
    )


async def consume_ticket_jti(
    jti: str,
    *,
    ttl_seconds: int,
    redis_client: Any = None,
) -> bool:
    """用 Redis ``SET NX EX`` 原子消费 ticket 的 ``jti``（一次性）。

    Returns:
        True = 首次消费（放行）；False = jti 已存在（重放，拒绝）。

    Raises:
        WsAuthError: jti 为空或 Redis 不可用（**fail-closed**，绝不放行）。
    """
    if not jti or not jti.strip():
        raise WsAuthError("ticket 缺少 jti")

    try:
        ttl = max(1, min(WS_TICKET_MAX_TTL_SECONDS, int(ttl_seconds)))
    except (TypeError, ValueError):
        ttl = 1
    key = f"{settings.ws_ticket_jti_key_prefix}{jti.strip()}"
    client = redis_client if redis_client is not None else get_redis()

    try:
        acquired = await client.set(key, "1", nx=True, ex=ttl)
    except Exception as exc:  # noqa: BLE001 - Redis 故障必须 fail-closed，且不回显细节
        # 只记录异常类型，避免异常文本带出键名/连接串等细节
        logger.error("WebSocket ticket 一次性消费失败（Redis 不可用）：%s", type(exc).__name__)
        raise WsAuthError("ticket 校验服务不可用") from exc

    return bool(acquired)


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

    #: 单连接推送超时（秒）：慢客户端/半开连接不能无限阻塞事件推送链路。
    SEND_TIMEOUT_SECONDS = 5.0

    def __init__(self) -> None:
        self._connections: dict[int, set[WebSocket]] = {}
        self._lock = asyncio.Lock()
        # 按用户串行化推送，保证同一 stream 的信封按 seq 顺序落到连接上，
        # 也避免多个协程并发对同一 WebSocket 调用 send_json。
        self._send_locks: dict[int, asyncio.Lock] = {}
        # 跨实例事件总线（Redis 不可用时自动降级为进程内直推）
        self._bus = get_ws_event_bus()

    async def start(self) -> None:
        """启动跨实例事件订阅（应用启动时调用；幂等）。"""

        async def _on_remote(user_id: int, message: dict[str, Any]) -> None:
            await self._deliver_remote(user_id, message)

        control_handler = None
        try:
            from app.core.orchestrator import handle_remote_control_command

            control_handler = handle_remote_control_command
        except Exception:  # noqa: BLE001 - 编排器加载失败不影响事件广播
            logger.debug("控制指令处理器注册失败", exc_info=True)
        try:
            await self._bus.start(on_remote_event=_on_remote, control_handler=control_handler)
        except Exception:  # noqa: BLE001 - 总线启动失败降级单实例
            logger.warning("WS 跨实例事件总线启动失败（降级单实例）", exc_info=True)

    async def stop(self) -> None:
        """关闭全部连接并停止事件总线（应用关闭时调用）。"""
        await self.close_all()
        try:
            await self._bus.stop()
        except Exception:  # noqa: BLE001 - 关闭阶段尽力而为
            logger.debug("停止 WS 事件总线异常", exc_info=True)

    async def _deliver_remote(self, user_id: int, message: dict[str, Any]) -> None:
        """交付经总线广播到本实例的远端事件（已带跨实例 seq，不再重复 stamp）。"""
        async with self._lock:
            sockets = list(self._connections.get(user_id, ()))
        if sockets:
            await self._send_many(user_id, sockets, message, stamp=False)

    async def connect(self, user_id: int, websocket: WebSocket) -> None:
        # 幂等：同一 socket 重复 connect 只登记一次、只自增一次 Gauge
        added = False
        async with self._lock:
            sockets = self._connections.setdefault(user_id, set())
            if websocket not in sockets:
                sockets.add(websocket)
                added = True
        if added:
            inc_ws_connections()

    async def disconnect(self, user_id: int, websocket: WebSocket) -> None:
        # 幂等：只有真正从登记表移除时才自减，重复断开/WARN 清理不会减穿
        removed = False
        async with self._lock:
            sockets = self._connections.get(user_id)
            if not sockets or websocket not in sockets:
                return
            sockets.discard(websocket)
            removed = True
            if not sockets:
                self._connections.pop(user_id, None)
        if removed:
            dec_ws_connections()

    async def send_to_user(self, user_id: int, message: dict[str, Any]) -> int:
        """向指定用户推送一条消息（跨实例广播 + 事件日志），返回本实例送达连接数。"""
        # 先经总线规范化（stream/seq/event_id）、落事件日志并广播到其它实例；
        # Redis 不可用时 publish 仅写进程内回放缓冲，不影响本地直推。
        try:
            message = await self._bus.publish(user_id, message)
        except Exception:  # noqa: BLE001 - 总线故障不能阻断本地推送
            logger.debug("WS 事件总线发布失败，降级本地直推", exc_info=True)
        async with self._lock:
            sockets = list(self._connections.get(user_id, ()))
        return await self._send_many(user_id, sockets, message, stamp=False)

    def is_user_online(self, user_id: int) -> bool:
        """用户是否至少有一个可用 WS 连接（用于主动提醒免打扰判断）。"""
        return any(
            websocket.client_state == WebSocketState.CONNECTED
            for websocket in self._connections.get(user_id, ())
        )

    async def broadcast(self, message: dict[str, Any]) -> int:
        """向所有在线连接推送（用于系统级通知）。"""
        async with self._lock:
            snapshot = [(uid, list(socks)) for uid, socks in self._connections.items()]
        sent = 0
        for user_id, sockets in snapshot:
            sent += await self._send_many(user_id, sockets, message)
        return sent

    async def _send_many(
        self,
        user_id: int,
        sockets: list[WebSocket],
        message: dict[str, Any],
        *,
        stamp: bool = True,
    ) -> int:
        # V2-A3：无 task/session 归属的事件（信封 stream_id=global）按用户分流出站，
        # 避免多个用户共享进程级 global seq 流导致前端误判「跳号」。
        # 已由事件总线规范化（stamp=False）的消息不再重复改写，避免 seq 错乱。
        if stamp:
            message = stamp_user_stream(message, user_id)
        sent = 0
        dead: list[WebSocket] = []
        send_lock = self._send_locks.setdefault(user_id, asyncio.Lock())
        async with send_lock:
            for websocket in sockets:
                if websocket.client_state != WebSocketState.CONNECTED:
                    dead.append(websocket)
                    continue
                try:
                    await asyncio.wait_for(
                        websocket.send_json(message),
                        timeout=self.SEND_TIMEOUT_SECONDS,
                    )
                    sent += 1
                except Exception as exc:  # noqa: BLE001 - 单连接发送失败/超时不能中断推送或无界阻塞
                    logger.warning(
                        "WebSocket 推送失败，移除连接：user_id=%s err=%s",
                        user_id, type(exc).__name__,
                    )
                    dead.append(websocket)
        for websocket in dead:
            await self.disconnect(user_id, websocket)
        return sent

    async def close_all(self) -> None:
        """关闭全部连接（应用关闭时调用）。"""
        async with self._lock:
            snapshot = [(uid, list(socks)) for uid, socks in self._connections.items()]
            removed = sum(len(socks) for _uid, socks in snapshot)
            self._connections.clear()
        if removed:
            # 登记表已清空：Gauge 同步归零（按实际移除数自减，钳制到 ≥0）
            dec_ws_connections(removed)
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
            except Exception:  # noqa: BLE001 - 连接已断开/发送异常时退出心跳循环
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


async def _reject_websocket(websocket: WebSocket, reason: str) -> None:
    # Uvicorn 将 accept 前的 close 映射为 HTTP 403；先 accept 再 close 才能传递 1008。
    await websocket.accept()
    await websocket.close(
        code=ws_status.WS_1008_POLICY_VIOLATION,
        reason=reason,
    )


@router.websocket("/ws/agent_status")
async def agent_status_endpoint(websocket: WebSocket) -> None:
    """唯一 WebSocket 端点：``/ws/agent_status?ticket={ticket}``（V2-A6）。

    连接建立前依次执行 Origin 校验与凭证校验（ticket 优先；旧 token 仅迁移开关放行），
    任一失败即以 1008（Policy Violation）关闭，不进入连接管理器。

    安全口径：
    - Origin 校验**最先**执行，ticket 不替代 Origin；
    - ticket 失败给客户端的 reason 固定为 ``ticket auth failed``，不区分过期/伪造/重放；
      服务端日志只记原因类别，不打印 ticket/JWT/完整 query；
    - Redis 一次性消费失败按 fail-closed 拒绝（1008）。
    """
    origin = websocket.headers.get("origin")

    # 1) Origin 校验（防 CSWSH）——保持最先执行
    if not is_origin_allowed(origin):
        logger.warning("WebSocket 连接被拒：Origin 不在白名单（origin=%r）", origin)
        await _reject_websocket(websocket, "origin not allowed")
        return

    # 2) ticket 优先；旧 token 默认拒绝，仅 settings.ws_allow_jwt_query=True 临时放行
    ticket = websocket.query_params.get("ticket")
    token = websocket.query_params.get("token")
    user_id: Optional[int] = None
    ticket_attempted = bool(ticket)
    try:
        if ticket:
            identity = validate_ws_ticket(ticket, origin=origin)
            # jti 只需存活到 ticket 过期即可；+1 秒吸收取整误差
            remaining_ttl = max(1, int(identity.expires_at - time.time()) + 1)
            if not await consume_ticket_jti(identity.jti, ttl_seconds=remaining_ttl):
                raise WsAuthError("ticket 已被使用")
            user_id = identity.user_id
        elif token:
            if not settings.ws_allow_jwt_query:
                # 默认安全：用户 JWT 不再允许出现在 WS URL；仅显式迁移开关放行
                raise WsAuthError("旧 token 查询参数已禁用，请使用 ticket")
            from app.services import auth_session  # noqa: WPS433

            legacy_identity = validate_token(token)
            try:
                active = await auth_session.verify_active_session(
                    legacy_identity.user_id, token
                )
            except auth_session.SessionCheckError as exc:
                raise WsAuthError("登录态校验服务不可用") from exc
            if not active:
                raise WsAuthError("登录态已失效")
            user_id = legacy_identity.user_id
        else:
            raise WsAuthError("缺少 ticket 查询参数")
    except WsAuthError as exc:
        # 日志只含类别（exc 文案不含任何凭证明文）；客户端 reason 进一步泛化
        logger.warning("WebSocket 连接被拒：%s", exc)
        await _reject_websocket(
            websocket,
            "ticket auth failed" if ticket_attempted else "ws auth failed",
        )
        return

    if user_id is None:  # 防御性：正常路径不会到达
        return

    # 3) 接受连接并登记
    await websocket.accept()
    await _manager.connect(user_id, websocket)
    logger.info(
        "WebSocket 已连接：user_id=%s，当前连接数=%d",
        user_id,
        _manager.connection_count,
    )

    # 3.1) 断线回放：携带 resume=stream:last_seq,... 时补发缺失事件（仅本人事件）。
    resume_cursors = parse_resume_param(websocket.query_params.get("resume"))
    if resume_cursors:
        try:
            missed = await get_ws_event_bus().replay_many(user_id, resume_cursors)
            for event in missed:
                await asyncio.wait_for(
                    websocket.send_json(event),
                    timeout=_manager.SEND_TIMEOUT_SECONDS,
                )
            logger.info(
                "WebSocket 回放完成：user_id=%s 流数=%d 事件数=%d",
                user_id,
                len(resume_cursors),
                len(missed),
            )
        except Exception:  # noqa: BLE001 - 回放失败不能影响实时连接
            logger.debug("WebSocket 断线回放失败", exc_info=True)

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
        await _manager.disconnect(user_id, websocket)
        logger.info(
            "WebSocket 已断开：user_id=%s，当前连接数=%d",
            user_id,
            _manager.connection_count,
        )


__all__ = [
    "ConnectionManager",
    "DEFAULT_ALLOWED_ORIGINS",
    "HEARTBEAT_TIMEOUT_SECONDS",
    "JwtIdentity",
    "WS_TICKET_MAX_TTL_SECONDS",
    "WS_TICKET_SCOPE",
    "WsAuthError",
    "WsTicketIdentity",
    "agent_status_endpoint",
    "consume_ticket_jti",
    "decode_jwt_claims",
    "get_connection_manager",
    "is_origin_allowed",
    "router",
    "utc_now_iso8601_ms",
    "validate_token",
    "validate_ws_ticket",
]