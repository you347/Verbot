"""唤醒回落的集成测试（契约 A 轮询端点 + 契约 B 兜底调用）。

覆盖范围
--------
- ``GET /api/v1/voice/wake/last`` 的 since 语义：无记录 → null；有新记录只返回一次；
  同一 since 重复轮询不重复返回；since >= at → null。
- 兜底未配置（三要件缺一）时**不发任何请求**：打桩 ``httpx.AsyncClient``，断言未被调用。
- 兜底请求失败时 ``_listen_streaming`` **仍继续**（不抛到外层），后续唤醒照常收口。

约定：不碰真麦克风、不连真 Redis、不发真实网络请求。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import queue
import sys
import time
from pathlib import Path
from typing import Any, Optional

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import state as core_state  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services.wake import (  # noqa: E402
    LAST_KEY,
    WakeConfig,
    WakeController,
    WakeDaemon,
)

SECRET = "unit-secret"
INTERNAL_KEY = "unit-internal-key"


# ---------------------------------------------------------------------------
# 假件
# ---------------------------------------------------------------------------


class _FakeRedis:
    """只实现端点用到的 get / delete（外加 publish_utterance 的 set）。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> Optional[str]:
        return self.store.get(key)

    async def set(self, key: str, value: str, **_kwargs: Any) -> None:
        self.store[key] = value

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


class _FakeSession:
    """按脚本返回 partial；不连 dashscope。"""

    def __init__(self, script: list[str]) -> None:
        self.script = script
        self.closed = False

    async def open(self) -> None:
        return None

    async def push_audio_chunk(self, _chunk: bytes) -> Optional[str]:
        return self.script.pop(0) if self.script else None

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        self.closed = True

    def current_text(self) -> str:
        return ""


def _run_scripted(daemon: WakeDaemon, steps: list[tuple[str, float]]) -> None:
    """按固定节拍喂音频块：每块触发脚本里的一个 partial，块间留出收口时间。

    不用「持续灌流」的原因：收口依赖静音窗口，灌流会让下一句 partial 在窗口结束前
    到达，把上一句指令覆盖掉（真实麦克风下两次说话间隔远大于窗口，不会这样）。
    """

    async def _run() -> None:
        audio: queue.Queue = queue.Queue()
        task = asyncio.create_task(daemon._listen_streaming(audio))
        await asyncio.sleep(0.05)
        for _label, delay in steps:
            audio.put(b"\x00\x00")
            await asyncio.sleep(delay)
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(_run())


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign_jwt(payload: dict, secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    head = _b64url(json.dumps(header, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64url(sig)}"


def _auth_header(user_id: int = 5) -> dict[str, str]:
    token = _sign_jwt({"user_id": user_id, "exp": int(time.time()) + 3600}, SECRET)
    return {"Authorization": f"Bearer {token}"}


def _configure(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> None:
    for key, value in kwargs.items():
        if key in ("jwt_secret", "internal_key") and isinstance(value, str):
            value = SecretStr(value)
        monkeypatch.setattr(settings, key, value)


# ---------------------------------------------------------------------------
# 契约 A：GET /api/v1/voice/wake/last
# ---------------------------------------------------------------------------


def test_wake_last_returns_record_once_then_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """since=0 取到记录；**同一 since 再轮询必须返回 null**（取走即消费）。"""
    fake = _FakeRedis()
    fake.store[LAST_KEY] = json.dumps(
        {"text": "列出任务列表", "matched": "你好沃博特", "at": 1000, "user_id": 5},
        ensure_ascii=False,
    )
    monkeypatch.setattr(core_state, "get_redis", lambda: fake)
    _configure(monkeypatch, jwt_secret=SECRET)

    with TestClient(app) as client:
        first = client.get("/api/v1/voice/wake/last?since=0", headers=_auth_header())
        second = client.get("/api/v1/voice/wake/last?since=0", headers=_auth_header())

    assert first.status_code == 200
    assert first.json() == {"text": "列出任务列表", "matched": "你好沃博特", "at": 1000}
    assert second.status_code == 200
    assert second.json() is None
    assert LAST_KEY not in fake.store


def test_wake_last_is_isolated_by_user_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """安全修复 #5：非归属用户轮询返回 null，且不得消费掉记录。"""
    fake = _FakeRedis()
    fake.store[LAST_KEY] = json.dumps(
        {"text": "只给用户 5 的指令", "matched": "沃博特", "at": 1000, "user_id": 5},
        ensure_ascii=False,
    )
    monkeypatch.setattr(core_state, "get_redis", lambda: fake)
    _configure(monkeypatch, jwt_secret=SECRET)

    with TestClient(app) as client:
        other = client.get("/api/v1/voice/wake/last?since=0", headers=_auth_header(user_id=9))
        assert other.status_code == 200 and other.json() is None
        assert LAST_KEY in fake.store
        owner = client.get("/api/v1/voice/wake/last?since=0", headers=_auth_header(user_id=5))

    assert owner.status_code == 200
    assert owner.json()["text"] == "只给用户 5 的指令"
    assert LAST_KEY not in fake.store


def test_wake_last_returns_null_when_no_record(monkeypatch: pytest.MonkeyPatch) -> None:
    """无新数据 → 200 + null（不是 204）。"""
    fake = _FakeRedis()
    monkeypatch.setattr(core_state, "get_redis", lambda: fake)
    _configure(monkeypatch, jwt_secret=SECRET)

    with TestClient(app) as client:
        response = client.get("/api/v1/voice/wake/last", headers=_auth_header())

    assert response.status_code == 200
    assert response.json() is None


def test_wake_last_ignores_record_not_newer_than_since(monkeypatch: pytest.MonkeyPatch) -> None:
    """记录 at <= since 表示客户端已消费过，不返回、也不消费掉（留给更早的 since）。"""
    fake = _FakeRedis()
    fake.store[LAST_KEY] = json.dumps(
        {"text": "旧指令", "matched": "沃博特", "at": 1000, "user_id": 5}
    )
    monkeypatch.setattr(core_state, "get_redis", lambda: fake)
    _configure(monkeypatch, jwt_secret=SECRET)

    with TestClient(app) as client:
        stale = client.get("/api/v1/voice/wake/last?since=1000", headers=_auth_header())
        fresh = client.get("/api/v1/voice/wake/last?since=999", headers=_auth_header())

    assert stale.status_code == 200 and stale.json() is None
    assert fresh.status_code == 200 and fresh.json()["text"] == "旧指令"
    assert LAST_KEY not in fake.store


def test_wake_last_requires_jwt(monkeypatch: pytest.MonkeyPatch) -> None:
    """鉴权继承 router 的 require_jwt_user：缺 Token → 401 + 40101。"""
    fake = _FakeRedis()
    monkeypatch.setattr(core_state, "get_redis", lambda: fake)
    _configure(monkeypatch, jwt_secret=SECRET)

    with TestClient(app) as client:
        response = client.get("/api/v1/voice/wake/last?since=0")

    assert response.status_code == 401
    assert response.json()["code"] == 40101


# ---------------------------------------------------------------------------
# 契约 B：兜底调用（best-effort）
# ---------------------------------------------------------------------------


def test_fallback_not_configured_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """三要件缺一 → 不创建 httpx 客户端、不发请求，只记 warning。"""
    created: list[str] = []

    class _ForbiddenClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            created.append("httpx.AsyncClient")

        async def post(self, *_args: Any, **_kwargs: Any) -> Any:  # pragma: no cover - 不应到达
            raise AssertionError("未配置兜底时不得发请求")

    _configure(
        monkeypatch,
        verbot_wake_fallback_url="",
        verbot_wake_user_id=0,
        verbot_wake_agent_id=0,
        verbot_wake_workspace="",
    )
    monkeypatch.setattr(httpx, "AsyncClient", _ForbiddenClient)

    session = _FakeSession(["你好沃博特", "列一下文件"])
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.2,
            utterance_max_s=1.0,
            ack_delay_s=0.0,
        ),
        controller=WakeController(redis_client=_FakeRedis()),
        speak=lambda _text: None,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    # 块 1 = 唤醒词；块 2 = 指令，之后留 0.4s 让静音窗口收口
    _run_scripted(daemon, [("wake", 0.05), ("cmd", 0.4)])

    assert created == []
    assert [e["type"] for e in daemon.events] == ["wake", "reply", "utterance"]


def test_fallback_request_failure_does_not_stop_listening(monkeypatch: pytest.MonkeyPatch) -> None:
    """兜底请求抛错后循环仍继续：第二次唤醒与收口照常发生。"""
    attempts: list[dict[str, Any]] = []

    class _FailingClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def post(self, path: str, *, json: dict[str, Any], headers: dict[str, str]) -> Any:
            attempts.append({"path": path, "json": json, "headers": dict(headers)})
            raise httpx.ConnectError("connection refused")

    _configure(
        monkeypatch,
        verbot_wake_fallback_url="http://127.0.0.1:8082",
        verbot_wake_user_id=1,
        verbot_wake_agent_id=2,
        verbot_wake_workspace="C:/demo",
        internal_key=INTERNAL_KEY,
    )
    monkeypatch.setattr(httpx, "AsyncClient", _FailingClient)

    # 第一句唤醒词用同音形态，第二句换成标准形态，避免被 woken_prefix 当成同一句
    session = _FakeSession(["你好霍博特", "第一句", "你好沃博特", "第二句"])
    controller = WakeController(redis_client=_FakeRedis())
    daemon = WakeDaemon(
        config=WakeConfig(
            cooldown_s=0.0,
            confirm_hits=1,
            utterance_silence_s=0.2,
            utterance_max_s=1.0,
            ack_delay_s=0.0,
        ),
        controller=controller,
        speak=lambda _text: None,
        audio_source=queue.Queue,
        asr_session_factory=lambda: session,
    )
    # 唤醒 → 指令 → （兜底失败）→ 再次唤醒 → 指令；每句后留 0.4s 收口
    _run_scripted(
        daemon,
        [("wake1", 0.05), ("cmd1", 0.4), ("wake2", 0.05), ("cmd2", 0.4)],
    )

    types = [e["type"] for e in daemon.events]
    assert types.count("utterance") == 2, types
    assert types.count("fallback") == 2, types
    assert all(e["ok"] is False for e in daemon.events if e["type"] == "fallback")

    assert len(attempts) == 2
    assert attempts[0]["path"] == "/api/v1/internal/wake/execute"
    assert attempts[0]["json"]["input_text"] == "第一句"
    assert "text" not in attempts[0]["json"]
    assert "at" not in attempts[0]["json"]
    assert attempts[0]["json"]["user_id"] == 1
    assert attempts[0]["json"]["agent_id"] == 2
    assert attempts[0]["json"]["workspace_path"] == "C:/demo"
    assert attempts[0]["headers"]["X-Internal-Key"] == INTERNAL_KEY

    last = asyncio.run(controller.last_utterance())
    assert last is not None and last["text"] == "第二句"
