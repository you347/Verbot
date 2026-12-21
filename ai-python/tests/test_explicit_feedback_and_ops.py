"""LA-11 / LA-14 / LA-15 单测：显式评价、效用衰减、运行时降级覆盖。

不依赖真 Redis / MySQL / Java：Redis 用内存 Fake，私有记忆用 SQLite 内存库，
Java 回调与语义事件用 spy/fake。
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from app.core import learning, memory
from app.core.config import settings
from app.services import semantic_events

_DDL = (
    "CREATE TABLE agent_memories ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "agent_id INTEGER NOT NULL, "
    "workspace_id INTEGER, "
    "category TEXT NOT NULL, "
    "content TEXT NOT NULL, "
    "source TEXT NOT NULL DEFAULT 'ai_auto', "
    "vector_id TEXT, "
    "expiry_type TEXT NOT NULL DEFAULT 'permanent', "
    "is_deleted INTEGER NOT NULL DEFAULT 0, "
    "version INTEGER NOT NULL DEFAULT 1, "
    "confidence TEXT, "
    "verified INTEGER NOT NULL DEFAULT 0, "
    "valid_until TEXT, "
    "acl TEXT, "
    "created_at TEXT, "
    "updated_at TEXT, "
    "utility_score REAL NOT NULL DEFAULT 0.5, "
    "use_count INTEGER NOT NULL DEFAULT 0, "
    "last_used_at TEXT, "
    "confirm_count INTEGER NOT NULL DEFAULT 0, "
    "contradict_count INTEGER NOT NULL DEFAULT 0)"
)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, name: str) -> str | None:
        return self.data.get(name)

    async def set(self, name: str, value: str, ex: int | None = None) -> bool:
        self.data[name] = value
        if ex is not None:
            self.ttls[name] = ex
        return True

    async def delete(self, name: str) -> int:
        self.data.pop(name, None)
        self.ttls.pop(name, None)
        return 1


class EventSpy:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> bool:
        self.calls.append(kwargs)
        return True


class FakeJava:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def report_learning_feedback(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(payload)
        return {"code": 200, "data": {"applied": len(payload.get("items", [])), "rejected": []}}


class FakeRedisFixture:
    def __init__(self) -> None:
        self.redis = FakeRedis()


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> Any:
    learning.reset_for_tests()
    semantic_events.reset_for_tests()

    async def _noop_emit(**kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(semantic_events, "emit", _noop_emit)
    yield
    learning.reset_for_tests()
    semantic_events.reset_for_tests()


@pytest.fixture()
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    redis = FakeRedis()
    monkeypatch.setattr("app.core.state.get_redis", lambda: redis)
    return redis


@pytest.fixture()
def sqlite_engine(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool
    from app.core import memory as memory_module

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with engine.begin() as conn:
        conn.execute(text(_DDL))
    monkeypatch.setattr(memory_module, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


def _seed(
    engine: Any,
    *,
    memory_id: int = 11,
    utility: float = 0.5,
    updated_at: datetime | None = None,
) -> None:
    from sqlalchemy import text

    stamp = (updated_at or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M:%S")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO agent_memories (id, user_id, agent_id, category, content, source, "
                "is_deleted, version, confidence, verified, created_at, updated_at, "
                "utility_score, use_count, confirm_count, contradict_count) VALUES ("
                ":id, 7, 3, 'experience', '经验正文', 'ai_auto', 0, 1, 'high', 0, "
                ":stamp, :stamp, :utility, 0, 0, 0)"
            ),
            {"id": memory_id, "stamp": stamp, "utility": utility},
        )


def _read(engine: Any, memory_id: int = 11) -> dict[str, Any]:
    from sqlalchemy import text

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM agent_memories WHERE id = :id"), {"id": memory_id}
        ).mappings().first()
    assert row is not None
    return dict(row)


# ---------------------------------------------------------------------------
# 显式评价（LA-11 / D1）
# ---------------------------------------------------------------------------


def test_explicit_feedback_disabled_returns_disabled_and_no_events(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis, sqlite_engine: Any
) -> None:
    _seed(sqlite_engine)
    monkeypatch.setattr(settings, "learning_feedback_enabled", False)
    spy = EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)

    out = run(
        learning.apply_explicit_feedback(task_id=801, user_id=7, agent_id=3, useful=True)
    )
    assert out["disabled"] is True
    assert out["applied"] == 0
    assert spy.calls == []
    assert fake_redis.data == {}


def test_explicit_feedback_positive_applies_private_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis, sqlite_engine: Any
) -> None:
    _seed(sqlite_engine, memory_id=11, utility=0.5)
    monkeypatch.setattr(settings, "learning_feedback_enabled", True)
    spy = EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)
    recalled = [{"memory_type": "agent_memory", "memory_id": 11}]
    run(learning.remember_recall_redis(802, recalled))
    assert json.loads(fake_redis.data["task:recall:802"]) == recalled
    assert fake_redis.ttls["task:recall:802"] == learning.TASK_MEMORY_REDIS_TTL_SECONDS

    first = run(
        learning.apply_explicit_feedback(
            task_id=802, user_id=7, agent_id=3, useful=True, run_id="r-802"
        )
    )
    assert first["signal"] == "explicit_positive"
    assert first["applied"] == 1
    assert first["private_count"] == 1
    assert first["shared_count"] == 0
    assert first["duplicate"] is False
    row = _read(sqlite_engine, 11)
    assert row["utility_score"] == pytest.approx(0.62)
    assert row["confirm_count"] == 1
    assert row["version"] == 2
    event = spy.calls[-1]
    assert event["event_type"] == "memory_feedback_applied"
    assert event["semantic_key"] == "memory_feedback:802:r-802:explicit_positive"
    assert event["payload"] == {
        "signal": "explicit_positive",
        "private_count": 1,
        "shared_count": 0,
        "applied_private": 1,
        "applied_shared": 0,
    }
    assert "经验正文" not in str(event)

    second = run(
        learning.apply_explicit_feedback(task_id=802, user_id=7, agent_id=3, useful=True)
    )
    assert second["duplicate"] is True
    assert second["applied"] == 0
    assert second["signal"] == "explicit_positive"
    assert _read(sqlite_engine, 11)["version"] == 2
    assert _read(sqlite_engine, 11)["utility_score"] == pytest.approx(0.62)


def test_explicit_feedback_negative_and_no_recall(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis, sqlite_engine: Any
) -> None:
    _seed(sqlite_engine, memory_id=12, utility=0.5)
    monkeypatch.setattr(settings, "learning_feedback_enabled", True)

    missing = run(
        learning.apply_explicit_feedback(task_id=803, user_id=7, agent_id=3, useful=False)
    )
    assert missing["no_recall"] is True
    assert missing["applied"] == 0

    run(
        learning.remember_recall_redis(
            804, [{"memory_type": "agent_memory", "memory_id": 12}]
        )
    )
    out = run(
        learning.apply_explicit_feedback(task_id=804, user_id=7, agent_id=3, useful=False)
    )
    assert out["signal"] == "explicit_negative"
    assert out["applied"] == 1
    row = _read(sqlite_engine, 12)
    assert row["utility_score"] == pytest.approx(0.25)
    assert row["contradict_count"] == 1


def test_explicit_feedback_shared_routed_to_java_callback(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis
) -> None:
    monkeypatch.setattr(settings, "learning_feedback_enabled", True)
    fake = FakeJava()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: fake)
    recalled = [{"memory_type": "global_memory", "memory_id": 55}]
    run(learning.remember_recall_redis(805, recalled))

    out = run(
        learning.apply_explicit_feedback(task_id=805, user_id=7, agent_id=3, useful=True)
    )
    assert out["applied"] == 1
    assert out["shared_count"] == 1
    assert len(fake.calls) == 1
    payload = fake.calls[0]
    assert payload["signal"] == "explicit_positive"
    assert payload["task_id"] == 805
    assert payload["items"] == [
        {"memory_type": "global_memory", "memory_id": 55, "delta": 0.12}
    ]


# ---------------------------------------------------------------------------
# 效用衰减（LA-15）
# ---------------------------------------------------------------------------


def test_decay_private_utilities_uses_90_day_half_life(sqlite_engine: Any) -> None:
    now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    _seed(sqlite_engine, memory_id=21, utility=0.8, updated_at=now - timedelta(days=90))
    _seed(sqlite_engine, memory_id=22, utility=0.8, updated_at=now - timedelta(hours=2))

    result = run(learning.decay_private_utilities(now=now, min_days=1.0))
    assert result["scanned"] == 2
    assert result["updated"] == 1
    assert result["skipped"] == 1
    # 90 天半衰期：0.5 + (0.8-0.5)*0.5 = 0.65
    assert _read(sqlite_engine, 21)["utility_score"] == pytest.approx(0.65)
    assert _read(sqlite_engine, 21)["version"] == 2
    assert _read(sqlite_engine, 21)["updated_at"] == "2026-12-21 12:00:00"
    assert _read(sqlite_engine, 22)["utility_score"] == pytest.approx(0.8)
    assert _read(sqlite_engine, 22)["version"] == 1


# ---------------------------------------------------------------------------
# 自动降级运行时覆盖（LA-15）
# ---------------------------------------------------------------------------


def test_runtime_override_forces_shadow_for_enforce_modes(
    monkeypatch: pytest.MonkeyPatch, fake_redis: FakeRedis
) -> None:
    monkeypatch.setattr(settings, "learning_feedback_enabled", True)
    monkeypatch.setattr(settings, "memory_utility_rerank_mode", "enforce")
    monkeypatch.setattr(settings, "memory_hybrid_mode", "enforce")
    monkeypatch.setattr(settings, "memory_utility_rollout_percent", 100)
    fake_redis.data[learning.RUNTIME_OVERRIDE_KEY] = json.dumps(
        {
            "utility_rerank_mode": "shadow",
            "hybrid_mode": "shadow",
            "reason": "rework_rate_rise",
            "degraded_at": "2026-12-21T10:00:00",
        }
    )

    override = run(learning.refresh_runtime_override())
    assert override["reason"] == "rework_rate_rise"
    ranking = learning.resolve_recall_ranking(123)
    assert ranking["mode"] == "shadow"
    assert ranking["effective"] == "baseline"
    assert ranking["compare"] is True
    assert memory._hybrid_mode() == "shadow"

    # 清除覆盖后恢复 enforce（运维 reset 后可回滚）
    fake_redis.data.pop(learning.RUNTIME_OVERRIDE_KEY)
    run(learning.refresh_runtime_override())
    assert learning.resolve_recall_ranking(123)["mode"] == "enforce"
    assert memory._hybrid_mode() == "enforce"
