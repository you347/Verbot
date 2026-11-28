"""本文件用途
------------
T7（P1 Wave 2）Agent 状态存储单测：锁定 ``app/core/state.py`` 将
``agent:status:{user_id}:{agent_id}`` 由「JSON 字符串 + 30s TTL」改为 **Hash**。

覆盖：
- 写入结构为 Hash，字段固定 ``status/task_id/message/agent_name/updated_at``（全 snake_case）；
- ``task_id`` 写为字符串（``None`` → 空串，与 Java ``parseLong`` 兼容）；
- **TTL 90s（R-10P 可配）**：每次写状态都 ``expire`` 续期；不得用 String ``set``；
- ``get_agent_status``：无键 → ``None``（不伪造 idle）；有键 → 返回 Hash 字段集；
- ``clear_agent_status``：删除键；
- WS 推送逻辑保持不变（``build_agent_status`` + ``send_to_user``）。

依据
----
- ``doc/电子规划/p1/P1落地设计.md`` §6.2（agent:status 为 Hash）
- ``doc/电子规划/ag/cards/R-10-TEAM-WAIT.md``（TTL 90s + 心跳续期，读不伪造）
- ``contracts/ws/events.md`` §5.1（agent_status data 字段）
- backend-java ``AgentServiceImpl.status()`` 使用 ``opsForHash().entries()`` 读取

运行方式
--------
    & "<micromamba>" run -p "<env>" python -m pytest tests/test_state.py -v
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import state  # noqa: E402

_KEY = "agent:status:1:5"


class _FakeRedis:
    """内存版异步 Redis 假件（覆盖 Hash 读写 + expire；String set 一律视为错误）。"""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.deleted: list[str] = []
        self.ttls: dict[str, int] = {}
        self.expire_calls: list[tuple[str, int]] = []

    async def hset(self, key: str, mapping: dict[str, str] | None = None, **kwargs: object) -> int:
        store = self.hashes.setdefault(key, {})
        for field, value in (mapping or {}).items():
            store[field] = value if isinstance(value, str) else str(value)
        return len(mapping or {})

    async def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    async def delete(self, key: str) -> int:
        self.deleted.append(key)
        return 1 if self.hashes.pop(key, None) is not None else 0

    async def expire(self, key: str, seconds: int) -> bool:
        self.ttls[key] = seconds
        self.expire_calls.append((key, seconds))
        return True

    async def exists(self, key: str) -> int:
        return 1 if key in self.hashes else 0

    async def set(self, *args: object, **kwargs: object) -> None:  # pragma: no cover - 守卫
        raise AssertionError("agent:status 不得使用 String set()")


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    fake = _FakeRedis()
    monkeypatch.setattr(state, "get_redis", lambda: fake)
    return fake


def _run(coro):
    import asyncio

    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 一、写入 Hash
# ---------------------------------------------------------------------------


def test_set_writes_hash_with_contract_fields(fake_redis: _FakeRedis) -> None:
    _run(
        state.set_agent_status(
            user_id=1,
            agent_id=5,
            agent_name="百炼助手",
            status="running",
            task_id=42,
            message="正在执行文件搜索...",
            publish=False,
        )
    )
    data = fake_redis.hashes[_KEY]
    assert set(data.keys()) == {"status", "task_id", "message", "agent_name", "updated_at"}
    assert data["status"] == "running"
    assert data["task_id"] == "42"
    assert data["message"] == "正在执行文件搜索..."
    assert data["agent_name"] == "百炼助手"
    assert data["updated_at"].endswith("Z")
    # R-10P：Hash 写入即续期 90s（默认，可配）
    assert fake_redis.ttls[_KEY] == state.AGENT_STATUS_TTL_SECONDS == 90


def test_task_id_none_is_empty_string(fake_redis: _FakeRedis) -> None:
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="idle", task_id=None, publish=False
        )
    )
    assert fake_redis.hashes[_KEY]["task_id"] == ""


def test_key_template_unchanged() -> None:
    assert state.AGENT_STATUS_KEY_TEMPLATE == "agent:status:{user_id}:{agent_id}"
    assert state.agent_status_key(1, 5) == _KEY


def test_ttl_defaults_to_90_and_renews_on_every_write(fake_redis: _FakeRedis) -> None:
    """每次写状态都续期 90s（心跳 30s < TTL 90s，不会瞬变 idle）。"""
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="running", task_id=1, publish=False
        )
    )
    fake_redis.ttls[_KEY] = 1  # 模拟临近过期
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="running", task_id=1, publish=False
        )
    )
    assert [ttl for _key, ttl in fake_redis.expire_calls] == [90, 90]
    assert fake_redis.ttls[_KEY] == 90


def test_ttl_env_override_and_invalid_fallback(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TTL 可配：环境变量正整数生效；非法/非正回落 90s。"""
    monkeypatch.setenv(state.AGENT_STATUS_TTL_ENV, "30")
    assert state.agent_status_ttl_seconds() == 30
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="running", publish=False
        )
    )
    assert fake_redis.ttls[_KEY] == 30

    monkeypatch.setenv(state.AGENT_STATUS_TTL_ENV, "not-a-number")
    assert state.agent_status_ttl_seconds() == 90
    monkeypatch.setenv(state.AGENT_STATUS_TTL_ENV, "0")
    assert state.agent_status_ttl_seconds() == 90


def test_expire_failure_does_not_reject_status_write(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """续期失败不推翻已写入状态（状态可见优先）。"""

    async def _boom(key: str, seconds: int) -> bool:
        raise RuntimeError("expire boom")

    monkeypatch.setattr(fake_redis, "expire", _boom)
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="done", publish=False
        )
    )
    assert fake_redis.hashes[_KEY]["status"] == "done"


def test_touch_agent_status_refreshes_updated_at_and_ttl(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """心跳续期只改 updated_at + TTL，不改 status/task_id/message，且不发 WS。"""
    _run(
        state.set_agent_status(
            user_id=1,
            agent_id=5,
            agent_name="A",
            status="running",
            task_id=42,
            message="执行中",
            publish=False,
        )
    )
    monkeypatch.setattr(state, "utc_now_iso8601_ms", lambda: "2099-01-01T00:00:00.000Z")
    fake_redis.ttls[_KEY] = 1
    renewed = _run(state.touch_agent_status(1, 5))
    data = fake_redis.hashes[_KEY]

    assert renewed is True
    assert data["updated_at"] == "2099-01-01T00:00:00.000Z"
    assert data["status"] == "running"
    assert data["task_id"] == "42"
    assert data["message"] == "执行中"
    assert fake_redis.ttls[_KEY] == 90


def test_touch_absent_status_does_not_create_hash(fake_redis: _FakeRedis) -> None:
    """键不存在时不创建半截 Hash（读侧不伪造）。"""
    assert _run(state.touch_agent_status(1, 5)) is False
    assert _KEY not in fake_redis.hashes


# ---------------------------------------------------------------------------
# 二、读取 / 清除
# ---------------------------------------------------------------------------


def test_get_returns_none_when_absent(fake_redis: _FakeRedis) -> None:
    assert _run(state.get_agent_status(1, 5)) is None


def test_get_roundtrip(fake_redis: _FakeRedis) -> None:
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="done", task_id=7, message="完成", publish=False
        )
    )
    data = _run(state.get_agent_status(1, 5))
    assert data is not None
    assert data["status"] == "done"
    assert data["task_id"] == "7"
    assert data["message"] == "完成"
    assert data["agent_name"] == "A"


def test_clear_deletes_key(fake_redis: _FakeRedis) -> None:
    _run(
        state.set_agent_status(
            user_id=1, agent_id=5, agent_name="A", status="idle", publish=False
        )
    )
    _run(state.clear_agent_status(1, 5))
    assert fake_redis.deleted == [_KEY]
    assert _run(state.get_agent_status(1, 5)) is None


# ---------------------------------------------------------------------------
# 三、WS 推送逻辑保持不变
# ---------------------------------------------------------------------------


class _FakeManager:
    def __init__(self) -> None:
        self.sent: list[tuple[int, dict]] = []

    async def send_to_user(self, user_id: int, message: dict) -> int:
        self.sent.append((user_id, message))
        return 1


def test_publish_pushes_agent_status_event(
    fake_redis: _FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = _FakeManager()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)

    _run(
        state.set_agent_status(
            user_id=1,
            agent_id=5,
            agent_name="百炼助手",
            status="waiting_input",
            task_id=9,
            message="等待用户输入",
            publish=True,
        )
    )

    assert len(manager.sent) == 1
    user_id, event = manager.sent[0]
    assert user_id == 1
    assert event["type"] == "agent_status"
    assert event["data"]["agent_id"] == 5
    assert event["data"]["agent_name"] == "百炼助手"
    assert event["data"]["status"] == "waiting_input"
    assert event["data"]["task_id"] == 9
    assert event["data"]["message"] == "等待用户输入"