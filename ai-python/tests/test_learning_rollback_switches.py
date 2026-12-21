"""LA-15 回滚开关逐一验证：默认值 + off/shadow/enforce 行为矩阵。

对应设计 D-LA-08 与运维手册「回滚开关演练」：任一能力恢复到默认值即可退回基线，
不删除数据/表/事件；Java 侧作业开关（auto-degrade / decay / proposals）在对应单测中
验证关闭时零 DB/HTTP 调用。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core import learning, memory, reflect
from app.core.config import Settings, settings


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _reset_learning(monkeypatch: pytest.MonkeyPatch) -> Any:
    learning.reset_for_tests()
    reflect.reset_for_tests()
    yield
    learning.reset_for_tests()
    reflect.reset_for_tests()


def test_default_switches_are_off_or_shadow() -> None:
    expected = {
        "learning_feedback_enabled": False,
        "memory_utility_rerank_mode": "shadow",
        "memory_utility_lambda": 0.25,
        "memory_utility_rollout_percent": 100,
        "memory_fts_enabled": False,
        "memory_hybrid_mode": "shadow",
        "reflection_enabled": False,
        "reflection_max_lessons": 3,
        "reflection_daily_cap": 200,
        "reflection_autonomy_proposals_enabled": False,
        "skill_draft_enabled": False,
        "eval_metrics_enabled": False,
    }
    for field, default in expected.items():
        assert Settings.model_fields[field].default == default, field


def test_learning_feedback_rollback_disables_ranking_and_explicit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "learning_feedback_enabled", False)
    monkeypatch.setattr(settings, "memory_utility_rerank_mode", "enforce")
    monkeypatch.setattr(settings, "memory_utility_rollout_percent", 100)

    ranking = learning.resolve_recall_ranking(123)
    assert ranking == {
        "effective": "baseline",
        "compare": False,
        "assigned": "baseline",
        "mode": "enforce",
    }
    out = run(
        learning.apply_explicit_feedback(task_id=1, user_id=7, agent_id=3, useful=True)
    )
    assert out["disabled"] is True
    assert out["applied"] == 0


def test_utility_rerank_mode_rollback_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "learning_feedback_enabled", True)
    monkeypatch.setattr(settings, "memory_utility_rollout_percent", 100)

    monkeypatch.setattr(settings, "memory_utility_rerank_mode", "off")
    off = learning.resolve_recall_ranking(123)
    assert off["effective"] == "baseline" and off["compare"] is False

    monkeypatch.setattr(settings, "memory_utility_rerank_mode", "shadow")
    shadow = learning.resolve_recall_ranking(123)
    assert shadow["effective"] == "baseline" and shadow["compare"] is True
    assert shadow["mode"] == "shadow"

    monkeypatch.setattr(settings, "memory_utility_rerank_mode", "enforce")
    enforce = learning.resolve_recall_ranking(123)
    assert enforce["effective"] == "utility" and enforce["compare"] is False
    assert enforce["mode"] == "enforce"


def test_fts_switch_off_returns_vector_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def _vector(*args: Any, **kwargs: Any):
        calls.append("vector")
        return []

    async def _fts(*args: Any, **kwargs: Any):
        raise AssertionError("memory_fts_enabled=false 时不得调用 FTS")

    monkeypatch.setattr(settings, "memory_fts_enabled", False)
    monkeypatch.setattr(settings, "memory_hybrid_mode", "enforce")
    monkeypatch.setattr(memory, "search_agent_memories", _vector)
    monkeypatch.setattr(memory, "_search_agent_memories_fts", _fts)

    hits = run(memory.search_agent_memories_hybrid(7, 3, "查询", top_k=5))
    assert hits == []
    assert calls == ["vector"]


def test_reflection_switch_off_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "reflection_enabled", False)

    def _forbidden(*args: Any, **kwargs: Any):
        raise AssertionError("reflection_enabled=false 不得调用 LLM")

    monkeypatch.setattr("app.core.llm.build_chat_model", _forbidden)
    state = {"task_id": 1, "user_id": 7, "agent_id": 3, "run_id": "r1"}
    assert run(reflect.maybe_reflect_state(state, task_status="done")) is None
