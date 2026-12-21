"""LA-1 / LA-04 / LA-06 单测：终态信号采集、私有效用落库、共享回调与影子排序。

不依赖真 MySQL / Java / Chroma / LLM：
- 私有 DB 用 SQLAlchemy + SQLite 内存库替身（含 LA-1 效用列）；
- Java 回调 / 语义事件 / 检索函数均用 fake / spy；
- 覆盖 4 类终态信号、幂等、K=5、预算超限、D2 verify 缺失、shadow 不改注入、
  enforce 生效与开关关闭零调用。
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import learning, orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402
from app.services import semantic_events  # noqa: E402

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


@pytest.fixture(autouse=True)
def _reset_learning_state(monkeypatch: pytest.MonkeyPatch) -> Any:
    learning.reset_for_tests()
    semantic_events.reset_for_tests()

    async def _noop_emit(**kwargs: Any) -> bool:
        return True

    # 默认静默事件上报，避免未显式注入 spy 的用例触网/等待重试
    monkeypatch.setattr(semantic_events, "emit", _noop_emit)
    yield
    learning.reset_for_tests()
    semantic_events.reset_for_tests()


@pytest.fixture()
def sqlite_engine(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool
    from app.core import memory

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with engine.begin() as conn:
        conn.execute(text(_DDL))
    monkeypatch.setattr(memory, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


def _seed_memory(
    engine: Any,
    *,
    memory_id: int = 11,
    user_id: int = 7,
    agent_id: int = 3,
    content: str = "用户偏好：咖啡只喝美式",
    utility: float = 0.5,
    confirm: int = 0,
    contradict: int = 0,
    confidence: str = "high",
    version: int = 1,
    is_deleted: int = 0,
) -> int:
    from sqlalchemy import text

    # 用当前时间作 updated_at：避免固定日期在跨天后触发 90 天半衰期导致断言漂移
    now_text = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO agent_memories (id, user_id, agent_id, category, content, source, "
                "is_deleted, version, confidence, verified, created_at, updated_at, "
                "utility_score, use_count, confirm_count, contradict_count) VALUES ("
                ":id, :user_id, :agent_id, 'experience', :content, 'ai_auto', :is_deleted, "
                ":version, :confidence, 0, :now_text, :now_text, "
                ":utility, 0, :confirm, :contradict)"
            ),
            {
                "id": memory_id,
                "user_id": user_id,
                "agent_id": agent_id,
                "content": content,
                "is_deleted": is_deleted,
                "version": version,
                "confidence": confidence,
                "utility": utility,
                "confirm": confirm,
                "contradict": contradict,
                "now_text": now_text,
            },
        )
    return memory_id


def _read_memory(engine: Any, memory_id: int = 11) -> dict[str, Any]:
    from sqlalchemy import text

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM agent_memories WHERE id = :id"), {"id": memory_id}
        ).mappings().first()
    assert row is not None
    return dict(row)


class _EventSpy:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> bool:
        self.calls.append(kwargs)
        return True

    def only(self, event_type: str) -> dict[str, Any]:
        matched = [c for c in self.calls if c.get("event_type") == event_type]
        assert len(matched) == 1, f"期望 1 条 {event_type}，实际 {len(matched)} 条"
        return matched[0]


class _FakeJavaFeedbackClient:
    def __init__(self, *, response: dict[str, Any] | None = None, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.response = response or {"code": 200, "message": "ok", "data": {"applied": 1, "rejected": []}}
        self.fail = fail

    async def report_learning_feedback(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(payload)
        if self.fail:
            raise RuntimeError("java down")
        return self.response


def _patch_java(monkeypatch: pytest.MonkeyPatch, client: Any) -> Any:
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: client)
    return client


def _enable(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> None:
    monkeypatch.setattr(settings, "learning_feedback_enabled", True)
    for key, value in kwargs.items():
        monkeypatch.setattr(settings, key, value)


# ---------------------------------------------------------------------------
# 开关关闭：零调用零事件
# ---------------------------------------------------------------------------


def test_switch_off_zero_calls_and_no_event(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine)
    monkeypatch.setattr(settings, "learning_feedback_enabled", False)

    class _ForbiddenClient:
        async def report_learning_feedback(self, payload: dict[str, Any]) -> dict[str, Any]:
            raise AssertionError("开关关闭时不得回调 Java")

    _patch_java(monkeypatch, _ForbiddenClient())
    spy = _EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)

    out = run(
        learning.settle_terminal_feedback(
            task_id=1001,
            run_id="run-1",
            user_id=7,
            agent_id=3,
            task_status="done",
            verify_passed=True,
            verify_missing=False,
            recalled=[
                {"memory_type": "agent_memory", "memory_id": 11},
                {"memory_type": "global_memory", "memory_id": 22},
            ],
        )
    )
    assert out is None
    assert spy.calls == []
    assert _read_memory(sqlite_engine)["utility_score"] == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 私有效用落库 + 四类终态信号
# ---------------------------------------------------------------------------


def test_reused_success_updates_private_utility_and_emits_counts_only(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine, memory_id=11, utility=0.5)
    _enable(monkeypatch)
    client = _patch_java(monkeypatch, _FakeJavaFeedbackClient())
    spy = _EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)

    out = run(
        learning.settle_terminal_feedback(
            task_id=1001,
            run_id="run-1",
            user_id=7,
            agent_id=3,
            task_status="done",
            verify_passed=True,
            verify_missing=False,
            recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
        )
    )

    assert out == {
        "signal": "task_reused_success",
        "private_count": 1,
        "shared_count": 0,
        "applied_private": 1,
        "applied_shared": 0,
    }
    row = _read_memory(sqlite_engine, 11)
    assert row["utility_score"] == pytest.approx(0.58)
    assert row["confirm_count"] == 1
    assert row["contradict_count"] == 0
    assert row["use_count"] == 1
    assert row["version"] == 2
    assert row["last_used_at"]
    assert row["confidence"] == "high"
    assert row["content"] == "用户偏好：咖啡只喝美式"  # 不改写正文
    assert client.calls == []

    event = spy.only("memory_feedback_applied")
    assert event["payload"] == {
        "signal": "task_reused_success",
        "private_count": 1,
        "shared_count": 0,
        "applied_private": 1,
        "applied_shared": 0,
    }
    assert "用户偏好" not in str(event)
    assert event["semantic_key"] == "memory_feedback:1001:run-1:task_reused_success"


def test_verified_success_without_recall_and_verify_missing_d2(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine, memory_id=11)
    _enable(monkeypatch)
    spy = _EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)

    # D2：verify 缺失 → 不结算正反馈
    missing = run(
        learning.settle_terminal_feedback(
            task_id=1002,
            run_id="run-2",
            user_id=7,
            agent_id=3,
            task_status="done",
            verify_passed=True,
            verify_missing=True,
            recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
        )
    )
    assert missing is None
    assert spy.calls == []
    assert _read_memory(sqlite_engine, 11)["utility_score"] == pytest.approx(0.5)

    # verify 通过且无召回 → task_verified_success（不作用于任何记忆）
    out = run(
        learning.settle_terminal_feedback(
            task_id=1003,
            run_id="run-3",
            user_id=7,
            agent_id=3,
            task_status="done",
            verify_passed=True,
            verify_missing=False,
            recalled=[],
        )
    )
    assert out is not None and out["signal"] == "task_verified_success"
    assert out["private_count"] == 0
    event = spy.only("memory_feedback_applied")
    assert event["payload"]["signal"] == "task_verified_success"


def test_budget_exceeded_writes_negative_not_positive(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine, memory_id=11, utility=0.5)
    _enable(monkeypatch)
    out = run(
        learning.settle_terminal_feedback(
            task_id=1004,
            run_id="run-4",
            user_id=7,
            agent_id=3,
            task_status="error",
            budget_exceeded=True,
            verify_passed=False,
            verify_missing=False,
            recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
        )
    )
    assert out is not None and out["signal"] == "task_failed"
    row = _read_memory(sqlite_engine, 11)
    assert row["utility_score"] == pytest.approx(0.47)
    assert row["confirm_count"] == 0
    assert row["contradict_count"] == 1
    assert row["confidence"] == "medium"  # high 降一档


def test_error_cancel_and_user_correction_signals(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine, memory_id=11)
    _seed_memory(sqlite_engine, memory_id=12)
    _enable(monkeypatch)

    # error → task_failed (-0.03)
    run(
        learning.settle_terminal_feedback(
            task_id=1005, run_id="r5", user_id=7, agent_id=3, task_status="error",
            recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
        )
    )
    assert _read_memory(sqlite_engine, 11)["utility_score"] == pytest.approx(0.47)

    # cancelled / user_stop → user_stop (-0.05)
    out_cancel = run(
        learning.settle_terminal_feedback(
            task_id=1006, run_id="r6", user_id=7, agent_id=3, task_status="cancelled",
            user_stopped=True,
            recalled=[{"memory_type": "agent_memory", "memory_id": 12}],
        )
    )
    assert out_cancel is not None and out_cancel["signal"] == "user_stop"
    assert _read_memory(sqlite_engine, 12)["utility_score"] == pytest.approx(0.45)

    # user_correction 优先于成功信号 (-0.15)
    out_corr = run(
        learning.settle_terminal_feedback(
            task_id=1007, run_id="r7", user_id=7, agent_id=3, task_status="done",
            verify_passed=True, verify_missing=False, user_corrected=True,
            recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
        )
    )
    assert out_corr is not None and out_corr["signal"] == "user_correction"
    assert _read_memory(sqlite_engine, 11)["utility_score"] == pytest.approx(0.32)


def test_retry_after_failure_signal(monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any) -> None:
    _seed_memory(sqlite_engine, memory_id=11, utility=0.5)
    _enable(monkeypatch)
    out = run(
        learning.settle_terminal_feedback(
            task_id=1008, run_id="r8", user_id=7, agent_id=3, task_status="done",
            verify_passed=True, verify_missing=False, retried=True, attempt_no=1,
            recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
        )
    )
    assert out is not None and out["signal"] == "retry_after_failure"
    assert _read_memory(sqlite_engine, 11)["utility_score"] == pytest.approx(0.44)


def test_same_task_duplicate_settlement_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine, memory_id=11, utility=0.5)
    _enable(monkeypatch)
    kwargs = dict(
        task_id=1009, run_id="r9", user_id=7, agent_id=3, task_status="done",
        verify_passed=True, verify_missing=False,
        recalled=[{"memory_type": "agent_memory", "memory_id": 11}],
    )
    first = run(learning.settle_terminal_feedback(**kwargs))
    second = run(learning.settle_terminal_feedback(**kwargs))
    assert first is not None and first["signal"] == "task_reused_success"
    assert second == {"duplicate": True, "signal": "task_reused_success"}
    row = _read_memory(sqlite_engine, 11)
    assert row["version"] == 2
    assert row["confirm_count"] == 1
    assert row["utility_score"] == pytest.approx(0.58)


def test_max_five_memories_settled_per_task(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    for idx in range(11, 18):
        _seed_memory(sqlite_engine, memory_id=idx)
    _enable(monkeypatch)
    recalled = [{"memory_type": "agent_memory", "memory_id": idx} for idx in range(11, 18)]
    out = run(
        learning.settle_terminal_feedback(
            task_id=1010, run_id="r10", user_id=7, agent_id=3, task_status="done",
            verify_passed=True, verify_missing=False, recalled=recalled,
        )
    )
    assert out is not None
    assert out["private_count"] == 5
    assert out["applied_private"] == 5
    for idx in range(11, 16):
        assert _read_memory(sqlite_engine, idx)["version"] == 2
    for idx in range(16, 18):
        assert _read_memory(sqlite_engine, idx)["version"] == 1


def test_private_feedback_keeps_verified_confirmed_after_two_confirms(
    monkeypatch: pytest.MonkeyPatch, sqlite_engine: Any
) -> None:
    _seed_memory(sqlite_engine, memory_id=11, utility=0.5, confirm=1, confidence="high")
    out = run(
        learning.apply_private_feedback(
            user_id=7, agent_id=3, memory_id=11, signal="explicit_positive", days_since=0.0
        )
    )
    assert out is not None
    assert out["confirm_count"] == 2
    assert out["verified"] is True
    assert out["utility"] == pytest.approx(0.62)
    row = _read_memory(sqlite_engine, 11)
    assert row["verified"] == 1
    assert row["confirm_count"] == 2


# ---------------------------------------------------------------------------
# 共享记忆：只回调 Java，不直连
# ---------------------------------------------------------------------------


def test_shared_memory_sent_to_java_callback_and_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable(monkeypatch)
    fake = _patch_java(
        monkeypatch,
        _FakeJavaFeedbackClient(
            response={"code": 200, "message": "ok", "data": {"applied": 1, "rejected": []}}
        ),
    )
    spy = _EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)

    out = run(
        learning.settle_terminal_feedback(
            task_id=1011,
            run_id="r11",
            user_id=7,
            agent_id=3,
            task_status="done",
            verify_passed=True,
            verify_missing=False,
            recalled=[{"memory_type": "global_memory", "memory_id": 55}],
        )
    )

    assert out is not None
    assert out["signal"] == "task_reused_success"
    assert out["shared_count"] == 1
    assert out["applied_shared"] == 1
    assert len(fake.calls) == 1
    payload = fake.calls[0]
    assert payload == {
        "task_id": 1011,
        "run_id": "r11",
        "agent_id": 3,
        "signal": "task_reused_success",
        "items": [{"memory_type": "global_memory", "memory_id": 55, "delta": 0.08}],
    }
    event = spy.only("memory_feedback_applied")
    assert event["payload"]["shared_count"] == 1
    assert event["payload"]["applied_shared"] == 1


def test_shared_callback_failure_is_fail_soft(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable(monkeypatch)
    fake = _patch_java(monkeypatch, _FakeJavaFeedbackClient(fail=True))
    out = run(
        learning.settle_terminal_feedback(
            task_id=1012, run_id="r12", user_id=7, agent_id=3, task_status="cancelled",
            user_stopped=True, recalled=[{"memory_type": "global_memory", "memory_id": 55}],
        )
    )
    assert out is not None
    assert len(fake.calls) == 1
    assert out["signal"] == "user_stop"
    assert out["applied_shared"] == 0


# ---------------------------------------------------------------------------
# LA-06：召回排序 shadow / enforce
# ---------------------------------------------------------------------------


def _hit(memory_id: int, distance: float) -> dict[str, Any]:
    return {
        "chroma_id": f"agent_memory:{memory_id}",
        "memory_type": "agent_memory",
        "source_id": memory_id,
        "agent_id": 3,
        "collection_name": "user_7_agent_3",
        "distance": distance,
        "content": f"记忆正文 {memory_id}",
        "memory": {"id": memory_id, "content": f"记忆正文 {memory_id}"},
    }


def _agent_config() -> AgentConfig:
    return AgentConfig(id=3, name="A", system_prompt="s", max_turns=2, temperature=0.1, tools=[])


def _state(task_id: int = 2001) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "user_id": 7,
        "agent_id": 3,
        "run_id": "run-rank",
        "input_text": "测试排序",
        "command_mode": "goal",
        "agent_config": _agent_config(),
    }


def _patch_memory_for_ranking(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from app.core import memory as memory_module

    calls: dict[str, list[Any]] = {"private": [], "shared": []}

    async def _private(user_id: int, agent_id: int, query: str, **kwargs: Any):
        variant = kwargs.get("ranking_variant", "baseline")
        calls["private"].append(variant)
        if variant == "utility":
            # 效用重排结果：memory_id=1 虽然距离更远，但效用更高被排到第一
            return [_hit(1, 0.30), _hit(2, 0.05)]
        # 基线：距离升序（2 更近在前）
        return [_hit(2, 0.05), _hit(1, 0.30)]

    async def _shared(user_id: int, query: str, **kwargs: Any):
        calls["shared"].append(kwargs.get("ranking_variant", "baseline"))
        return []

    async def _progress(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(memory_module, "search_agent_memories", _private)
    monkeypatch.setattr(memory_module, "search_global_memories", _shared)
    monkeypatch.setattr(orch, "_emit_task_progress", _progress)
    return calls


def test_shadow_ranking_injects_baseline_but_compares_utility(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch_memory_for_ranking(monkeypatch)
    spy = _EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)
    _enable(
        monkeypatch,
        memory_recall_enabled=True,
        memory_utility_rerank_mode="shadow",
        memory_utility_rollout_percent=100,
    )

    out = run(orch._recall_memories_for_task(_state(2001)))

    assert calls["private"] == ["baseline", "utility"]
    assert "[private|memory_id=2]" in out["memory_recall_context"]
    assert out["memory_recall_context"].index("memory_id=2") < out["memory_recall_context"].index("memory_id=1")
    assert out["memory_recall_ids"] == [
        {"memory_type": "agent_memory", "memory_id": 2},
        {"memory_type": "agent_memory", "memory_id": 1},
    ]
    payload = spy.only("memory_recalled")["payload"]
    assert payload["ranking_variant"] == "baseline"
    assert learning.get_recall(2001) == [
        {"memory_type": "agent_memory", "memory_id": 2},
        {"memory_type": "agent_memory", "memory_id": 1},
    ]


def test_enforce_ranking_uses_utility_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch_memory_for_ranking(monkeypatch)
    spy = _EventSpy()
    monkeypatch.setattr(semantic_events, "emit", spy)
    _enable(
        monkeypatch,
        memory_recall_enabled=True,
        memory_utility_rerank_mode="enforce",
        memory_utility_rollout_percent=100,
    )

    out = run(orch._recall_memories_for_task(_state(2002)))

    assert calls["private"] == ["utility"]
    assert out["memory_recall_ids"] == [
        {"memory_type": "agent_memory", "memory_id": 1},
        {"memory_type": "agent_memory", "memory_id": 2},
    ]
    payload = spy.only("memory_recalled")["payload"]
    assert payload["ranking_variant"] == "utility"


def test_ranking_rollout_bucket_zero_falls_back_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch_memory_for_ranking(monkeypatch)
    monkeypatch.setattr(semantic_events, "emit", _EventSpy())
    _enable(
        monkeypatch,
        memory_recall_enabled=True,
        memory_utility_rerank_mode="enforce",
        memory_utility_rollout_percent=0,
    )
    run(orch._recall_memories_for_task(_state(2003)))
    assert calls["private"] == ["baseline"]


def test_ranking_bucket_stable_across_calls() -> None:
    assert learning.task_ranking_bucket(12345) == learning.task_ranking_bucket(12345)
    assert 0 <= learning.task_ranking_bucket(12345) < 100
