"""本文件用途
------------
``/ws/voice_stream`` 端点单测（P2，契约 ``contracts/ws/events.md`` §5.7）。

覆盖
----
1. 握手拒绝：缺 Origin / 非法 Origin / 缺 token / 非法 token（**与 ``ws/agent_status`` 同一套**）；
2. 上行解析：二进制 PCM 帧 → 会话；``commit`` / ``close`` 文本帧；
3. 下行转发：``asr_final`` 事件送达客户端；
4. **VAD 自动断句**：检测到 ``speech_end`` 自动 ``commit``；VAD 不可用时降级、不阻塞；
5. 上游不可用：``open()`` 失败 → 回一条 ``asr_error``（不泄漏堆栈）。

上游 ``dashscope`` **不联网**：用假会话替换 ``asr.StreamingAsrSession``。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import voice as voice_router  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.voice_stream import build_asr_final  # noqa: E402
from app.services import asr as asr_service  # noqa: E402
from app.services.vad import VadEvent  # noqa: E402

_SECRET = "unit-secret"
_ORIGIN = "http://localhost:5175"
_PATH = "/ws/voice_stream"


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _valid_token(user_id: int = 7, *, secret: str = _SECRET) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"user_id": user_id, "exp": int(time.time()) + 3600}
    head = _b64url(json.dumps(header, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64url(sig)}"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "jwt_secret", SecretStr(_SECRET))
    # 安全修复 #2：旧 ?token= 默认关闭；既有远端链路用例显式开启迁移开关，
    # 新 ticket 路径与“默认拒绝旧 token”在 TestTicketAuth 中单独验证。
    monkeypatch.setattr(settings, "voice_stream_allow_jwt_query", True)
    return TestClient(app)


def _voice_ticket(
    user_id: int = 7,
    *,
    scope: str = "voice_stream",
    jti: str = "jti-voice-1",
    origin: str | None = _ORIGIN,
    secret: str = _SECRET,
    exp_offset: int = 60,
) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    payload: dict[str, object] = {
        "scope": scope,
        "user_id": user_id,
        "jti": jti,
        "iat": now,
        "exp": now + exp_offset,
    }
    if origin is not None:
        payload["origin"] = origin
    head = _b64url(json.dumps(header, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64url(sig)}"


class _TicketRedis:
    async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None):
        return True


def _url(token: str | None = None, **params: str) -> str:
    query = {k: v for k, v in params.items()}
    if token is not None:
        query["token"] = token
    if not query:
        return _PATH
    from urllib.parse import urlencode

    return f"{_PATH}?{urlencode(query)}"


# ---------------------------------------------------------------------------
# 假会话 / 假 VAD
# ---------------------------------------------------------------------------


class _FakeSession:
    """替换 ``asr.StreamingAsrSession``：不联网，记录调用。"""

    instances: list["_FakeSession"] = []
    open_error: Exception | None = None

    def __init__(self, *, language=None, session_id=None) -> None:  # noqa: ANN001
        self.language = language
        self.session_id = session_id
        self.events: asyncio.Queue = asyncio.Queue()
        self.chunks: list[bytes] = []
        self.commits = 0
        self.closed = False
        type(self).instances.append(self)

    async def open(self) -> None:
        if type(self).open_error is not None:
            raise type(self).open_error

    async def push_audio_chunk(self, chunk: bytes):
        self.chunks.append(chunk)
        return None

    async def commit(self) -> str:
        self.commits += 1
        await self.events.put(build_asr_final(self.session_id or "s", f"终稿{self.commits}"))
        return f"终稿{self.commits}"

    async def close(self) -> None:
        self.closed = True


class _FakeVad:
    def __init__(self, *, available: bool = True, speech_end: bool = False) -> None:
        self._available = available
        self._speech_end = speech_end
        self.frames = 0

    def available(self) -> bool:
        return self._available

    def reset(self) -> None:
        self.frames = 0

    def new_stream(self) -> "_FakeVad":
        """新接口：每连接独立 VAD 状态；测试替身返回自身即可。"""
        return self

    def process(self, frame) -> VadEvent:  # noqa: ANN001
        self.frames += 1
        return VadEvent(probability=0.9 if self._speech_end else 0.01, is_speech=False, speech_end=self._speech_end)


@pytest.fixture()
def fake_session(monkeypatch: pytest.MonkeyPatch):
    _FakeSession.instances = []
    _FakeSession.open_error = None
    monkeypatch.setattr(asr_service, "StreamingAsrSession", _FakeSession)
    return _FakeSession


@pytest.fixture()
def fake_vad(monkeypatch: pytest.MonkeyPatch):
    def _install(*, available: bool = True, speech_end: bool = False) -> _FakeVad:
        vad = _FakeVad(available=available, speech_end=speech_end)
        monkeypatch.setattr(voice_router, "get_vad", lambda: vad)
        return vad

    return _install


# ---------------------------------------------------------------------------
# 1. 握手拒绝
# ---------------------------------------------------------------------------


class TestHandshake:
    def test_rejects_missing_origin(self, client: TestClient) -> None:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(_url(_valid_token())):
                pass

    def test_rejects_bad_origin(self, client: TestClient) -> None:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                _url(_valid_token()), headers={"origin": "http://evil.example"}
            ):
                pass

    def test_rejects_missing_token(self, client: TestClient) -> None:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(_url(), headers={"origin": _ORIGIN}):
                pass

    def test_rejects_bad_signature(self, client: TestClient) -> None:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                _url(_valid_token(secret="wrong-secret")), headers={"origin": _ORIGIN}
            ):
                pass

    def test_legacy_token_disabled_by_default(
        self, monkeypatch: pytest.MonkeyPatch, client: TestClient
    ) -> None:
        """安全修复 #2：?token= 默认拒绝（即使签名有效）。"""
        monkeypatch.setattr(settings, "voice_stream_allow_jwt_query", False)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}):
                pass

    def test_rejects_ws_scope_ticket(
        self, monkeypatch: pytest.MonkeyPatch, client: TestClient
    ) -> None:
        """#2：ws/agent_status 的 ticket 不可用于语音流（scope 隔离）。"""
        monkeypatch.setattr(settings, "voice_stream_allow_jwt_query", False)
        ticket = _voice_ticket(scope="ws", jti="jti-ws")
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(_url(ticket=ticket), headers={"origin": _ORIGIN}):
                pass


# ---------------------------------------------------------------------------
# 2~4. 正常链路
# ---------------------------------------------------------------------------


class TestStreaming:
    def test_voice_ticket_accepted(
        self,
        monkeypatch: pytest.MonkeyPatch,
        client: TestClient,
        fake_session,
        fake_vad,
    ) -> None:
        """#2：有效独立语音短票可建立流式连接（一次性消费成功）。"""
        monkeypatch.setattr(settings, "voice_stream_allow_jwt_query", False)
        from app.routers import ws as ws_router

        monkeypatch.setattr(ws_router, "get_redis", lambda: _TicketRedis())
        fake_vad(available=False)
        with client.websocket_connect(
            _url(ticket=_voice_ticket(jti="jti-voice-ok")), headers={"origin": _ORIGIN}
        ) as ws:
            ws.send_text(json.dumps({"type": "stop"}))

    def test_binary_frames_reach_session(self, client: TestClient, fake_session, fake_vad) -> None:
        fake_vad(available=False)  # 关掉 VAD，专注验证上行
        with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}) as ws:
            ws.send_bytes(b"\x01\x02" * 512)
            ws.send_text('{"type":"close"}')

        session = fake_session.instances[-1]
        assert session.chunks == [b"\x01\x02" * 512]
        assert session.closed is True

    def test_commit_frame_yields_final(self, client: TestClient, fake_session, fake_vad) -> None:
        fake_vad(available=False)
        with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}) as ws:
            ws.send_text('{"type":"commit"}')
            event = ws.receive_json()
            ws.send_text('{"type":"close"}')

        assert event["type"] == "asr_final"
        assert event["data"]["text"] == "终稿1"
        assert set(event.keys()) == {"type", "timestamp", "data"}
        assert fake_session.instances[-1].commits == 1

    def test_vad_speech_end_triggers_auto_commit(
        self, client: TestClient, fake_session, fake_vad
    ) -> None:
        vad = fake_vad(available=True, speech_end=True)
        with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}) as ws:
            ws.send_bytes(b"\x00" * asr_service.STREAM_FRAME_BYTES)  # 恰好一帧
            event = ws.receive_json()
            ws.send_text('{"type":"close"}')

        assert event["type"] == "asr_final"
        assert vad.frames == 1
        assert fake_session.instances[-1].commits == 1

    def test_vad_unavailable_does_not_block(
        self, client: TestClient, fake_session, fake_vad
    ) -> None:
        """VAD 不可用 → 不自动断句，但链路照常（松键 commit 仍可用）。"""
        fake_vad(available=False)
        with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}) as ws:
            ws.send_bytes(b"\x00" * asr_service.STREAM_FRAME_BYTES * 3)
            ws.send_text('{"type":"commit"}')
            event = ws.receive_json()
            ws.send_text('{"type":"close"}')

        assert event["type"] == "asr_final"
        assert fake_session.instances[-1].commits == 1

    def test_illegal_upstream_frame_is_ignored(
        self, client: TestClient, fake_session, fake_vad
    ) -> None:
        fake_vad(available=False)
        with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}) as ws:
            ws.send_text("not-json")
            ws.send_text('{"type":"bogus"}')
            ws.send_text('{"type":"commit"}')  # 仍应正常工作
            event = ws.receive_json()
            ws.send_text('{"type":"close"}')

        assert event["type"] == "asr_final"

    def test_session_id_and_language_passed(
        self, client: TestClient, fake_session, fake_vad
    ) -> None:
        fake_vad(available=False)
        with client.websocket_connect(
            _url(_valid_token(), session_id="sess-abc", language="zh"), headers={"origin": _ORIGIN}
        ) as ws:
            ws.send_text('{"type":"close"}')

        session = fake_session.instances[-1]
        assert session.session_id == "sess-abc"
        assert session.language == "zh"


# ---------------------------------------------------------------------------
# 5. 上游不可用
# ---------------------------------------------------------------------------


class TestUpstreamFailure:
    def test_open_failure_sends_asr_error(self, client: TestClient, fake_session, fake_vad) -> None:
        fake_vad(available=False)
        fake_session.open_error = ApiError(
            ErrorCode.INTERNAL_ERROR, "上游语音服务不可用", http_status=503
        )
        with client.websocket_connect(_url(_valid_token()), headers={"origin": _ORIGIN}) as ws:
            event = ws.receive_json()

        assert event["type"] == "asr_error"
        assert event["data"]["code"] == ErrorCode.INTERNAL_ERROR
        assert "堆栈" not in event["data"]["message"]
        assert fake_session.instances[-1].closed is True
