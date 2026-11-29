"""本文件用途
------------
V2-A6（WS ticket 与传输隐私）Python 门禁：

- ticket 验签/claims 校验（scope=ws、user_id、jti、exp≤60s、可选 Origin 绑定）；
- Redis ``SET NX EX`` 一次性消费（首次放行、重放拒绝、Redis 故障 fail-closed）；
- 端点鉴权矩阵：正常 ticket / 过期 / 伪造 / 重放 / 换 Origin / Origin 先校验 /
  旧 ``?token=`` 默认拒绝 + 迁移开关放行；
- 日志脱敏：ticket/JWT 明文不进入应用日志；客户端 1008 reason 不区分失败细节。

依据
----
- ``contracts/ws/events.md`` §2（V2-A6 鉴权段）；
- ``doc/电子规划/ag/cards/V2-A6-WS-TICKET-PRIVACY.md`` §4.2 / §5（V-1/V-2/V-3）。

运行方式
--------
    python -m pytest tests/test_v2a6_ws_ticket.py -v
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import sys
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from fastapi.testclient import TestClient  # noqa: F401  # 仅用于类型标注，不在本文件创建 lifespan
from starlette.websockets import WebSocketDisconnect  # noqa: F401  # noqa: F401

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import ws  # noqa: E402

_SECRET = "unit-secret"
_OTHER_SECRET = "other-secret"
_URL = "/ws/agent_status"
_ORIGIN = "http://localhost:5175"


def _set(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> None:
    for key, value in kwargs.items():
        if key in ("jwt_secret", "internal_key") and isinstance(value, str):
            value = SecretStr(value)
        monkeypatch.setattr(settings, key, value)


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign_jwt(payload: dict, secret: str, alg: str = "HS256") -> str:
    header = {"alg": alg, "typ": "JWT"}
    head = _b64url(json.dumps(header, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), digest).digest()
    return f"{head}.{body}.{_b64url(sig)}"


def _ticket(
    *,
    user_id: int = 7,
    jti: str = "jti-1",
    scope: str = "ws",
    iat: int | None = None,
    exp: int | None = None,
    origin: str | None = None,
    secret: str = _SECRET,
) -> str:
    current = int(time.time())
    issued = current if iat is None else iat
    expires = issued + 60 if exp is None else exp
    claims: dict[str, object] = {
        "scope": scope,
        "user_id": user_id,
        "jti": jti,
        "iat": issued,
        "exp": expires,
    }
    if origin is not None:
        claims["origin"] = origin
    return _sign_jwt(claims, secret)


@pytest.fixture(scope="module")
def client():
    """模块级 TestClient：只启动一次 lifespan。

    本文件用例较多；反复创建 TestClient 会在 Windows + Python 3.13/3.14 下放大
    Effect 队列启动重放线程的退出竞态（基线既有问题，非本卡引入）。共用一次
    lifespan 既避免该竞态，也不影响每个用例的连接级断言。

    H3B-G：module 级 TestClient 的 lifespan 早于 conftest 的函数级
    ``_isolate_effect_lifespan`` 执行；必须在创建 TestClient 前用 module 级
    MonkeyPatch 关闭 effect 启动/重放，否则全量 CI 会偶发 ``_retry_dead_sync``
    原生 access violation。Effect 队列本身由 ``test_effect_queue.py`` 与
    ``effects_lifespan`` marker 覆盖。
    """
    from _pytest.monkeypatch import MonkeyPatch

    from app import main as app_main

    async def _no_start() -> dict:
        return {}

    async def _no_replay(_handlers) -> None:
        return None

    patch = MonkeyPatch()
    patch.setattr(app_main, "_start_effect_queue", _no_start)
    patch.setattr(app_main, "_startup_effect_replay", _no_replay)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        patch.undo()


def _connect(client: TestClient, query: str, origin: str | None = _ORIGIN):
    url = _URL if not query else f"{_URL}?{query}"
    headers = {} if origin is None else {"Origin": origin}
    return client.websocket_connect(url, headers=headers)


def _expect_ticket_rejected(
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
    ticket: str,
    *,
    origin: str | None = _ORIGIN,
) -> WebSocketDisconnect:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with _connect(client, f"ticket={ticket}", origin=origin) as websocket:
            websocket.receive_text()
    return excinfo.value


class _FakeRedis:
    """最小 Redis 桩：只实现 SET NX EX 语义。"""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expirations: dict[str, int | None] = {}
        self.fail = False

    async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None):
        if self.fail:
            raise ConnectionError("redis down")
        if nx and key in self.values:
            return None
        self.values[key] = value
        self.expirations[key] = ex
        return True


# ---------------------------------------------------------------------------
# 一、配置默认值与 ticket 校验
# ---------------------------------------------------------------------------


def test_default_config_is_fail_closed() -> None:
    """旧 token 默认拒绝、ticket TTL ≤60、jti 前缀存在（代码默认值，不读 .env）。"""
    from app.core.config import Settings

    assert Settings.model_fields["ws_allow_jwt_query"].default is False
    assert Settings.model_fields["ws_ticket_ttl_seconds"].default == 60
    assert Settings.model_fields["ws_ticket_jti_key_prefix"].default == "ws:ticket:jti:"


def test_valid_ticket_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    now = time.time()
    ticket = _ticket(jti="jti-ok", origin=_ORIGIN)
    identity = ws.validate_ws_ticket(ticket, origin=_ORIGIN, now=now)
    assert identity.user_id == 7
    assert identity.jti == "jti-ok"
    assert identity.expires_at > now
    assert identity.origin == _ORIGIN
    assert not hasattr(identity, "raw_token"), "ticket 身份不得携带原文，避免误入日志"


def test_ticket_fixed_vector_matches_java(monkeypatch: pytest.MonkeyPatch) -> None:
    """跨语言固定向量：Java 单测同 header/payload/secret，Python 必须可验签。"""
    _set(monkeypatch, jwt_secret=_SECRET)
    fixed = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzY29wZSI6IndzIiwidXNlcl9pZCI6NywianRpIjoiZml4ZWRqdGkiLCJpYXQiOjE3MDAwMDAwMDAsImV4cCI6MTcwMDAwMDA2MH0."
        "tF3sloWCRCZZTzsT1b6dOzQ3a-QqmABqakGPxv97fSM"
    )
    identity = ws.validate_ws_ticket(fixed, now=1_700_000_000)
    assert identity.user_id == 7
    assert identity.jti == "fixedjti"


def test_expired_ticket_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket(exp=int(time.time()) - 1), now=time.time())


def test_forged_ticket_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket(secret=_OTHER_SECRET))


def test_ticket_user_cannot_be_swapped(monkeypatch: pytest.MonkeyPatch) -> None:
    """换用户：把 user_id 从 7 改成 9 但不重签 → 签名校验拒绝。"""
    _set(monkeypatch, jwt_secret=_SECRET)
    ticket = _ticket(user_id=7, jti="jti-user-swap")
    head, body, sig = ticket.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    payload["user_id"] = 9
    tampered_body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(f"{head}.{tampered_body}.{sig}")


def test_ticket_scope_jti_user_required(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket(scope="api"))
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket(jti=""))
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_sign_jwt({"scope": "ws", "jti": "j", "exp": int(time.time()) + 30}, _SECRET))


def test_ticket_ttl_over_60_seconds_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET, ws_ticket_ttl_seconds=60)
    now = int(time.time())
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket(iat=now, exp=now + 61))
    # 缺 iat 时按「当前 -> exp」判断，同样拒绝长期凭证
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(
            _sign_jwt({"scope": "ws", "user_id": 7, "jti": "j", "exp": now + 61}, _SECRET)
        )
    # iat 写成未来时间也不能绕过「从现在起 ≤60s(+时钟偏差)」的绝对上限
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket(iat=now + 3600, exp=now + 3660))


def test_ticket_origin_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    ticket = _ticket(origin="http://evil.example")
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(ticket, origin=_ORIGIN)
    # 未绑定 Origin 的 ticket 不因 Origin 不同而失败（Origin 白名单仍由端点先校验）
    assert ws.validate_ws_ticket(_ticket(), origin=_ORIGIN).user_id == 7


def test_missing_secret_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret="")
    with pytest.raises(ws.WsAuthError):
        ws.validate_ws_ticket(_ticket())


# ---------------------------------------------------------------------------
# 二、Redis 一次性消费
# ---------------------------------------------------------------------------


def test_consume_jti_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, ws_ticket_jti_key_prefix="ws:ticket:jti:")
    fake = _FakeRedis()
    first = asyncio.run(ws.consume_ticket_jti("j1", ttl_seconds=30, redis_client=fake))
    second = asyncio.run(ws.consume_ticket_jti("j1", ttl_seconds=30, redis_client=fake))
    assert first is True
    assert second is False
    assert fake.expirations["ws:ticket:jti:j1"] == 30


def test_consume_jti_ttl_is_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, ws_ticket_jti_key_prefix="ws:ticket:jti:")
    fake = _FakeRedis()
    asyncio.run(ws.consume_ticket_jti("j-long", ttl_seconds=300, redis_client=fake))
    asyncio.run(ws.consume_ticket_jti("j-zero", ttl_seconds=0, redis_client=fake))
    assert fake.expirations["ws:ticket:jti:j-long"] == 60
    assert fake.expirations["ws:ticket:jti:j-zero"] == 1


def test_consume_jti_redis_failure_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, ws_ticket_jti_key_prefix="ws:ticket:jti:")
    fake = _FakeRedis()
    fake.fail = True
    with pytest.raises(ws.WsAuthError) as excinfo:
        asyncio.run(ws.consume_ticket_jti("j1", ttl_seconds=30, redis_client=fake))
    assert "j1" not in str(excinfo.value), "错误文案不得包含 jti"


# ---------------------------------------------------------------------------
# 三、端点鉴权矩阵（1008）
# ---------------------------------------------------------------------------


def _fake_consume(monkeypatch: pytest.MonkeyPatch, *, fail: bool = False):
    calls: list[tuple[str, int]] = []

    async def _consume(jti: str, *, ttl_seconds: int, redis_client=None) -> bool:
        calls.append((jti, ttl_seconds))
        if fail:
            raise ws.WsAuthError("ticket 校验服务不可用")
        return True

    monkeypatch.setattr(ws, "consume_ticket_jti", _consume)
    return calls


def test_endpoint_accepts_valid_ticket(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    calls = _fake_consume(monkeypatch)
    with _connect(client, f"ticket={_ticket(jti='jti-ok')}"):
        pass
    assert len(calls) == 1
    jti, ttl = calls[0]
    assert jti == "jti-ok"
    assert 1 <= ttl <= 60


def test_endpoint_accepts_handshake_before_closing_replayed_ticket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)

    async def _consume(jti: str, *, ttl_seconds: int, redis_client=None) -> bool:
        return False

    monkeypatch.setattr(ws, "consume_ticket_jti", _consume)

    class RecordingWebSocket:
        def __init__(self) -> None:
            self.headers = {"origin": _ORIGIN}
            self.query_params = {"ticket": _ticket(jti="jti-replay")}
            self.calls: list[tuple] = []

        async def accept(self) -> None:
            self.calls.append(("accept",))

        async def close(self, *, code: int, reason: str) -> None:
            self.calls.append(("close", code, reason))

    socket = RecordingWebSocket()
    asyncio.run(ws.agent_status_endpoint(socket))
    assert socket.calls == [
        ("accept",),
        ("close", 1008, "ticket auth failed"),
    ]


def test_endpoint_replay_is_rejected(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    seen: set[str] = set()

    async def _consume(jti: str, *, ttl_seconds: int, redis_client=None) -> bool:
        if jti in seen:
            return False
        seen.add(jti)
        return True

    monkeypatch.setattr(ws, "consume_ticket_jti", _consume)
    ticket = _ticket(jti="jti-replay")
    with _connect(client, f"ticket={ticket}"):
        pass
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with _connect(client, f"ticket={ticket}") as websocket:
            websocket.receive_text()
    assert excinfo.value.code == 1008
    assert excinfo.value.reason == "ticket auth failed"


@pytest.mark.parametrize(
    "ticket_factory",
    [
        lambda: _ticket(exp=int(time.time()) - 1),
        lambda: _ticket(secret=_OTHER_SECRET),
        lambda: _ticket(scope="api"),
        lambda: _ticket(jti=""),
    ],
    ids=["expired", "forged", "wrong-scope", "missing-jti"],
)
def test_endpoint_rejects_invalid_ticket_generically(
    monkeypatch: pytest.MonkeyPatch, client: TestClient, ticket_factory
) -> None:
    calls = _fake_consume(monkeypatch)
    ticket = ticket_factory()
    exc = _expect_ticket_rejected(monkeypatch, client, ticket)
    assert exc.code == 1008
    assert exc.reason == "ticket auth failed", "客户端不应看到过期/伪造/重放等细节"
    assert calls == [], "验签失败不应触发 Redis 消费"


def test_endpoint_rejects_origin_mismatch(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    calls = _fake_consume(monkeypatch)
    ticket = _ticket(origin="http://evil.example")
    exc = _expect_ticket_rejected(monkeypatch, client, ticket)
    assert exc.code == 1008
    assert exc.reason == "ticket auth failed"
    assert calls == []


def test_endpoint_checks_origin_before_ticket(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    calls = _fake_consume(monkeypatch)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with _connect(client, f"ticket={_ticket()}", origin="http://evil.example") as websocket:
            websocket.receive_text()
    assert excinfo.value.code == 1008
    assert excinfo.value.reason == "origin not allowed"
    assert calls == [], "Origin 必须先于 ticket 校验，ticket 不被消费"


def test_endpoint_redis_failure_is_closed(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    _fake_consume(monkeypatch, fail=True)
    exc = _expect_ticket_rejected(monkeypatch, client, _ticket())
    assert exc.code == 1008
    assert exc.reason == "ticket auth failed"


def test_endpoint_missing_ticket_is_rejected(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with _connect(client, "") as websocket:
            websocket.receive_text()
    assert excinfo.value.code == 1008
    assert excinfo.value.reason == "ws auth failed"


# ---------------------------------------------------------------------------
# 四、旧 ?token= 迁移开关（V-3）
# ---------------------------------------------------------------------------


def _user_jwt(user_id: int = 9) -> str:
    return _sign_jwt({"user_id": user_id, "exp": int(time.time()) + 3600}, _SECRET)


def test_legacy_token_rejected_by_default(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    with pytest.raises(WebSocketDisconnect) as excinfo:
        with _connect(client, f"token={_user_jwt()}") as websocket:
            websocket.receive_text()
    assert excinfo.value.code == 1008
    assert excinfo.value.reason == "ws auth failed"


def test_legacy_token_allowed_only_with_explicit_flag(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=True)
    with _connect(client, f"token={_user_jwt(user_id=9)}"):
        pass


# ---------------------------------------------------------------------------
# 五、日志脱敏（ticket/JWT 不落应用日志）
# ---------------------------------------------------------------------------


def test_logs_never_contain_ticket_or_jwt(
    monkeypatch: pytest.MonkeyPatch, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET, ws_allow_jwt_query=False)
    seen: set[str] = set()

    async def _consume(jti: str, *, ttl_seconds: int, redis_client=None) -> bool:
        if jti in seen:
            return False
        seen.add(jti)
        return True

    monkeypatch.setattr(ws, "consume_ticket_jti", _consume)
    ticket = _ticket(jti="jti-log-secret")
    caplog.set_level(logging.DEBUG, logger="app.routers.ws")

    with _connect(client, f"ticket={ticket}"):
        pass
    # 失败路径（重放）也不得打印 ticket 原文
    with pytest.raises(WebSocketDisconnect):
        with _connect(client, f"ticket={ticket}") as websocket:
            websocket.receive_text()

    assert ticket not in caplog.text
    assert "jti-log-secret" not in caplog.text
    assert "ticket=" not in caplog.text


def test_uvicorn_access_and_error_logs_redact_ticket_query() -> None:
    """Uvicorn 自身会记录完整 WS URL；access/error 两个 logger 都必须脱敏。"""
    from app.main import _install_ws_credential_redaction

    _install_ws_credential_redaction()
    secret = "header.payload.signature-secret"
    cases = [
        (
            "uvicorn.access",
            '%s - "%s %s HTTP/%s" %s',
            ("127.0.0.1:1", "GET", f"/ws/agent_status?ticket={secret}&x=1", "1.1", 200),
        ),
        (
            "uvicorn.error",
            "%s - %s",
            ("127.0.0.1:1", f"/ws/agent_status?ticket={secret}"),
        ),
    ]
    for logger_name, template, args in cases:
        record = logging.LogRecord(
            logger_name, logging.INFO, __file__, 1, template, args, None
        )
        logger = logging.getLogger(logger_name)
        for item in logger.filters:
            item.filter(record)
        rendered = record.getMessage()
        assert secret not in rendered, f"{logger_name} 仍含 ticket 明文"
        assert "ticket=<redacted>" in rendered or "ticket=%3Credacted%3E" in rendered