"""本文件用途
------------
T7（P1 Wave 2）Agent 状态存储单测：锁定 ``app/core/state.py`` 将
``agent:status:{user_id}:{agent_id}`` 由「JSON 字符串 + 30s TTL」改为 **Hash**。

覆盖：
- 写入结构为 Hash，字段固定 ``status/task_id/message/agent_name/updated_at``（全 snake_case）；
- ``task_id`` 写为字符串（``None`` → 空串，与 Java ``parseLong`` 兼容）；
- **无 TTL**（不再写 30s；不得调用 ``set``/``expire``）；
- ``get_agent_status``：无键 → ``None``；有键 → 返回 Hash 字段集；
- ``clear_agent_status``：删除键；
- WS 推送逻辑保持不变（``build_agent_status`` + ``send_to_user``）。

依据
----
- ``doc/电子规划/p1/P1落地设计.md`` §6.2（agent:status 为 Hash、字段、TTL 无）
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
    """内存版异步 Redis 假件（仅覆盖 Hash 读写；String set/expire 一律视为错误）。"""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.deleted: list[str] = []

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

    async def set(self, *args: object, **kwargs: object) -> None:  # pragma: no cover - 守卫
        raise AssertionError("agent:status 不得再使用 String set()")

    async def expire(self, *args: object, **kwargs: object) -> None:  # pragma: no cover - 守卫
        raise AssertionError("agent:status 不得再设置 TTL")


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