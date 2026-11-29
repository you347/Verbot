"""本文件用途
------------
T7（P1 Wave 2）WebSocket 鉴权单测：锁定 ``app/routers/ws.py`` 的 **fail-closed
真实签名校验**（对齐 ``voice.py::require_jwt_user``）。

覆盖：
- 伪签名 / 过期 / 无签名（alg=none）/ 无 token / 非 HMAC 算法 → 均被拒（``WsAuthError``）；
- **``JWT_SECRET`` 缺失时【拒绝】连接**（不再退化为「只验结构并放行」）；
- 端点层：上述场景一律以 1008 关闭；Origin 校验仍生效（防 CSWSH）；
- 端点路径与放行 Origin 未被改动（回归护栏）。

依据
----
- ``doc/电子规划/p1/P1落地设计.md`` §6.3、§9.2（40101 用于无签名/过期/伪签名）
- ``doc/安全沙箱设计.md`` §十 检查清单第 13 项（WebSocket JWT 签名校验）、第 14 项（Origin）
- ``contracts/ws/events.md`` §2（token 查询参数 + Origin 校验）

运行方式
--------
    & "<micromamba>" run -p "<env>" python -m pytest tests/test_ws_auth.py -v
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

# 保证无论从哪个目录运行 pytest，都能 import app 包
AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import ws  # noqa: E402
from app.routers.ws import WsAuthError, validate_token  # noqa: E402

_SECRET = "unit-secret"


def _set(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> None:
    # V2-A6：旧 ?token= 默认拒绝；本文件专门回归旧路径，显式打开迁移开关。
    kwargs.setdefault("ws_allow_jwt_query", True)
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
    if alg == "none":
        return f"{head}.{body}."
    digest = {"HS256": hashlib.sha256, "HS384": hashlib.sha384, "HS512": hashlib.sha512}[alg]
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), digest).digest()
    return f"{head}.{body}.{_b64url(sig)}"


def _valid_token(user_id: int = 7, *, secret: str = _SECRET, now: float | None = None) -> str:
    current = time.time() if now is None else now
    return _sign_jwt({"user_id": user_id, "exp": int(current) + 3600}, secret)


def _token_with_alg(alg: str, payload: dict) -> str:
    """构造 header.alg 任意、签名段为占位的 token（用于算法白名单用例）。"""
    header = {"alg": alg, "typ": "JWT"}
    head = _b64url(json.dumps(header, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    return f"{head}.{body}.{_b64url(b'fake-signature')}"


# ---------------------------------------------------------------------------
# 一、validate_token（核心签名校验函数）
# ---------------------------------------------------------------------------


def test_valid_signature_returns_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    identity = validate_token(_valid_token(user_id=7))
    assert identity.user_id == 7
    assert identity.raw_token


def test_forged_signature_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    forged = _sign_jwt({"user_id": 1, "exp": int(time.time()) + 3600}, "other-secret")
    with pytest.raises(WsAuthError):
        validate_token(forged)


def test_expired_token_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    token = _sign_jwt({"user_id": 1, "exp": 1000}, _SECRET)
    with pytest.raises(WsAuthError):
        validate_token(token, now=2000)


def test_alg_none_without_signature_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    with pytest.raises(WsAuthError):
        validate_token(_sign_jwt({"user_id": 1, "exp": int(time.time()) + 3600}, "", "none"))


def test_missing_token_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    with pytest.raises(WsAuthError):
        validate_token(None)
    with pytest.raises(WsAuthError):
        validate_token("   ")


def test_unsupported_algorithm_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    token = _token_with_alg("RS256", {"user_id": 1, "exp": int(time.time()) + 3600})
    with pytest.raises(WsAuthError):
        validate_token(token)


def test_missing_jwt_secret_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """核心安全缺口：密钥缺失时【拒绝】，绝不退化为「只验结构并放行」。"""
    _set(monkeypatch, jwt_secret="")
    with pytest.raises(WsAuthError):
        validate_token(_valid_token())


# ---------------------------------------------------------------------------
# 二、端点 /ws/agent_status（1008 关闭 + Origin 校验）
# ---------------------------------------------------------------------------

_URL = "/ws/agent_status"
_ORIGIN = "http://localhost:5175"


def _connect_headers(origin: str | None = _ORIGIN) -> dict[str, str]:
    return {} if origin is None else {"Origin": origin}


def _expect_rejected(monkeypatch: pytest.MonkeyPatch, token: str | None, origin: str | None = _ORIGIN):
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    url = _URL if token is None else f"{_URL}?token={token}"
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect(url, headers=_connect_headers(origin)) as websocket:
                websocket.receive_text()
    return excinfo.value


def test_endpoint_rejects_forged_token_with_1008(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    forged = _sign_jwt({"user_id": 1, "exp": int(time.time()) + 3600}, "other-secret")
    exc = _expect_rejected(monkeypatch, forged)
    assert exc.code == 1008


def test_endpoint_rejects_expired_token_with_1008(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    expired = _sign_jwt({"user_id": 1, "exp": 1000}, _SECRET)
    exc = _expect_rejected(monkeypatch, expired)
    assert exc.code == 1008


def test_endpoint_rejects_missing_token_with_1008(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    exc = _expect_rejected(monkeypatch, None)
    assert exc.code == 1008


def test_endpoint_rejects_when_jwt_secret_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """密钥缺失时端点必须拒绝（此前会退化放行）。"""
    _set(monkeypatch, jwt_secret="")
    exc = _expect_rejected(monkeypatch, _valid_token())
    assert exc.code == 1008


def test_endpoint_rejects_disallowed_origin_with_1008(monkeypatch: pytest.MonkeyPatch) -> None:
    _set(monkeypatch, jwt_secret=_SECRET)
    exc = _expect_rejected(monkeypatch, _valid_token(), origin="http://evil.example")
    assert exc.code == 1008


def test_endpoint_rejects_missing_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET)
    exc = _expect_rejected(monkeypatch, _valid_token(), origin=None)
    assert exc.code == 1008


def test_endpoint_accepts_valid_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WS_ALLOW_MISSING_ORIGIN", raising=False)
    _set(monkeypatch, jwt_secret=_SECRET)
    with TestClient(app) as client:
        with client.websocket_connect(
            f"{_URL}?token={_valid_token(user_id=9)}", headers=_connect_headers()
        ):
            # 成功建立连接即通过（不进入长循环，退出上下文即关闭）
            pass


# ---------------------------------------------------------------------------
# 三、回归护栏：端点路径 / 事件 / Origin 逻辑未被改动
# ---------------------------------------------------------------------------


def test_router_path_unchanged() -> None:
    paths = {route.path for route in ws.router.routes}
    assert paths == {_URL}


def test_allowed_origins_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WS_ALLOWED_ORIGINS", raising=False)
    assert ws.DEFAULT_ALLOWED_ORIGINS == ("http://localhost:5175", "http://127.0.0.1:5175")
    assert ws.is_origin_allowed("http://localhost:5175") is True
    assert ws.is_origin_allowed("http://127.0.0.1:5175") is True
    assert ws.is_origin_allowed("http://evil.example") is False


def test_heartbeat_interval_unchanged() -> None:
    assert ws.HEARTBEAT_TIMEOUT_SECONDS == 60