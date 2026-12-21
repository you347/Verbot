"""LA-1 / LA-03 单测：学习规则纯函数（``app/core/learning_rules.py``）。

覆盖（docs/06-learning-adaptation-design.md §19.5 LA-03）：
- 表驱动覆盖 §5.1 全部信号；
- 效用上下夹紧 [0.05, 0.95]；
- 90 天半衰期；
- verified（确认 ≥2 且 > 反证）；
- confidence 降档；
- D2 口径（verify 缺失 → 不返回 task_verified_success）；
- 确定性（同输入同输出）；
- rank_candidates 冷启动不吃亏 / 效用重排 / 稳定排序。
"""

from __future__ import annotations

import math

import pytest

from app.core import learning_rules as rules


def test_signal_delta_table_covers_frozen_enum() -> None:
    assert set(rules.SIGNAL_NAMES) == {
        "explicit_positive",
        "explicit_negative",
        "task_verified_success",
        "task_reused_success",
        "task_failed",
        "retry_after_failure",
        "user_correction",
        "user_stop",
        "memory_edited",
        "memory_rejected",
    }
    assert rules.SIGNAL_DELTA["explicit_positive"] == pytest.approx(0.12)
    assert rules.SIGNAL_DELTA["explicit_negative"] == pytest.approx(-0.25)
    assert rules.SIGNAL_DELTA["task_verified_success"] == pytest.approx(0.05)
    assert rules.SIGNAL_DELTA["task_reused_success"] == pytest.approx(0.08)
    assert rules.SIGNAL_DELTA["task_failed"] == pytest.approx(-0.03)
    assert rules.SIGNAL_DELTA["retry_after_failure"] == pytest.approx(-0.06)
    assert rules.SIGNAL_DELTA["user_correction"] == pytest.approx(-0.15)
    assert rules.SIGNAL_DELTA["user_stop"] == pytest.approx(-0.05)
    assert rules.SIGNAL_DELTA["memory_edited"] == pytest.approx(-0.20)
    assert all(abs(v) <= rules.MAX_DELTA for v in rules.SIGNAL_DELTA.values())


@pytest.mark.parametrize(
    ("signal", "expected_utility", "expected_confirm", "expected_contradict", "expected_confidence"),
    [
        ("explicit_positive", 0.62, 1, 0, "medium"),
        ("explicit_negative", 0.25, 0, 1, "low"),
        ("task_verified_success", 0.55, 1, 0, "medium"),
        ("task_reused_success", 0.58, 1, 0, "medium"),
        ("task_failed", 0.47, 0, 1, "low"),
        ("retry_after_failure", 0.44, 0, 1, "low"),
        ("user_correction", 0.35, 0, 1, "low"),
        ("user_stop", 0.45, 0, 1, "low"),
        ("memory_edited", 0.30, 0, 1, "low"),
    ],
)
def test_apply_feedback_table_all_numeric_signals(
    signal: str,
    expected_utility: float,
    expected_confirm: int,
    expected_contradict: int,
    expected_confidence: str,
) -> None:
    out = rules.apply_feedback(0.5, 0, 0, signal)
    assert out["utility"] == pytest.approx(expected_utility)
    assert out["confirm_count"] == expected_confirm
    assert out["contradict_count"] == expected_contradict
    assert out["verified"] is False
    assert out["confidence"] == expected_confidence


def test_apply_feedback_memory_rejected_is_hard_exclude_no_math() -> None:
    out = rules.apply_feedback(0.73, 2, 0, "memory_rejected")
    assert out["utility"] == pytest.approx(0.73)
    assert out["confirm_count"] == 2
    assert out["contradict_count"] == 0
    assert out["verified"] is True
    assert out["confidence"] == "medium"


def test_apply_feedback_unknown_signal_raises() -> None:
    with pytest.raises(ValueError):
        rules.apply_feedback(0.5, 0, 0, "not-a-signal")
    with pytest.raises(ValueError):
        rules.effective_signal_delta("not-a-signal")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (-1.0, 0.05),
        (0.0, 0.05),
        (0.05, 0.05),
        (0.5, 0.5),
        (0.95, 0.95),
        (1.0, 0.95),
        (99.0, 0.95),
        (float("nan"), 0.5),
    ],
)
def test_clamp_utility_bounds(raw: float, expected: float) -> None:
    assert rules.clamp_utility(raw) == pytest.approx(expected)


def test_apply_feedback_clamps_both_directions() -> None:
    high = rules.apply_feedback(0.93, 0, 0, "explicit_positive")
    assert high["utility"] == pytest.approx(0.95)
    low = rules.apply_feedback(0.08, 0, 0, "explicit_negative")
    assert low["utility"] == pytest.approx(0.05)


def test_apply_decay_half_life_90_days_relative_to_neutral() -> None:
    assert rules.apply_decay(0.9, 0.0) == pytest.approx(0.9)
    assert rules.apply_decay(0.9, 90.0) == pytest.approx(0.7)
    assert rules.apply_decay(0.1, 90.0) == pytest.approx(0.3)
    assert rules.apply_decay(0.5, 3650.0) == pytest.approx(0.5)
    # 非正/非法天数不衰减
    assert rules.apply_decay(0.9, -10.0) == pytest.approx(0.9)
    assert rules.apply_decay(0.9, float("nan")) == pytest.approx(0.9)


def test_apply_feedback_decays_after_delta() -> None:
    out = rules.apply_feedback(0.5, 0, 0, "explicit_positive", days_since=90.0)
    # u'=0.62 → 相对中性 0.5 半衰期 → 0.56
    assert out["utility"] == pytest.approx(0.56)


@pytest.mark.parametrize(
    ("confirm", "contradict", "expected"),
    [
        (0, 0, False),
        (1, 0, False),
        (2, 0, True),
        (2, 1, True),
        (2, 2, False),
        (3, 2, True),
        (3, 3, False),
    ],
)
def test_verified_requires_two_confirms_and_more_than_contradicts(
    confirm: int, contradict: int, expected: bool
) -> None:
    # 硬排除信号不改计数，可直接验证 verified 判定公式
    out = rules.apply_feedback(0.5, confirm, contradict, "memory_rejected")
    assert out["verified"] is expected

    # 正向信号使 confirm+1，再按公式复核
    out_positive = rules.apply_feedback(0.5, confirm, contradict, "explicit_positive")
    assert out_positive["verified"] is (confirm + 1 >= 2 and confirm + 1 > contradict)


def test_confidence_downshifts_on_contradictions() -> None:
    one = rules.apply_feedback(0.5, 0, 0, "task_failed", initial_confidence="high")
    assert one["confidence"] == "medium"
    two = rules.apply_feedback(0.5, 0, 1, "task_failed", initial_confidence="high")
    assert two["confidence"] == "low"
    low_stays = rules.apply_feedback(0.5, 0, 5, "task_failed", initial_confidence="low")
    assert low_stays["confidence"] == "low"
    positive_keeps = rules.apply_feedback(0.5, 1, 0, "explicit_positive", initial_confidence="high")
    assert positive_keeps["confidence"] == "high"


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        # D2：verify 缺失 / 未通过都不结算正反馈
        (
            dict(task_status="done", budget_exceeded=False, verify_passed=True, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=True),
            None,
        ),
        (
            dict(task_status="done", budget_exceeded=False, verify_passed=None, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=False),
            None,
        ),
        (
            dict(task_status="done", budget_exceeded=False, verify_passed=False, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=False),
            None,
        ),
        # 正向：verify 通过且未缺失
        (
            dict(task_status="done", budget_exceeded=False, verify_passed=True, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=False),
            "task_verified_success",
        ),
        # 重试后成功
        (
            dict(task_status="done", budget_exceeded=False, verify_passed=True, retried=True,
                 user_corrected=False, user_stopped=False, verify_missing=False),
            "retry_after_failure",
        ),
        # 预算超限不写正反馈
        (
            dict(task_status="done", budget_exceeded=True, verify_passed=True, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=False),
            "task_failed",
        ),
        # 终态 error
        (
            dict(task_status="error", budget_exceeded=False, verify_passed=None, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=True),
            "task_failed",
        ),
        # 用户停止
        (
            dict(task_status="cancelled", budget_exceeded=False, verify_passed=None, retried=False,
                 user_corrected=False, user_stopped=True, verify_missing=True),
            "user_stop",
        ),
        # 用户纠正优先级最高
        (
            dict(task_status="done", budget_exceeded=False, verify_passed=True, retried=False,
                 user_corrected=True, user_stopped=False, verify_missing=False),
            "user_correction",
        ),
        # waiting_input 不是结算终态
        (
            dict(task_status="waiting_input", budget_exceeded=False, verify_passed=None, retried=False,
                 user_corrected=False, user_stopped=False, verify_missing=True),
            None,
        ),
    ],
)
def test_decide_terminal_signal_matrix(kwargs: dict, expected: str | None) -> None:
    assert rules.decide_terminal_signal(**kwargs) == expected


def test_determinism_same_input_same_output() -> None:
    a = rules.apply_feedback(0.5123, 1, 0, "task_reused_success", days_since=17.5)
    b = rules.apply_feedback(0.5123, 1, 0, "task_reused_success", days_since=17.5)
    assert a == b
    key_a = rules.signal_dedupe_key(42, "run-1", "task_failed", 1)
    key_b = rules.signal_dedupe_key(42, "run-1", "task_failed", 1)
    assert key_a == key_b
    assert len(key_a) == 64
    assert key_a != rules.signal_dedupe_key(42, "run-1", "task_failed", 2)


def test_effective_signal_delta_override_respects_range() -> None:
    assert rules.effective_signal_delta("task_failed") == pytest.approx(-0.03)
    assert rules.effective_signal_delta(
        "task_failed", {"task_failed": -0.1}
    ) == pytest.approx(-0.1)
    # 超出 ±0.3 的覆盖被忽略（回退常量）
    assert rules.effective_signal_delta(
        "task_failed", {"task_failed": -9.0}
    ) == pytest.approx(-0.03)


def test_rank_candidates_cold_start_utility_does_not_penalize() -> None:
    candidates = [
        {"id": 1, "distance": 0.2, "utility_score": 0.5},
        {"id": 2, "distance": 0.1, "utility_score": 0.5},
        {"id": 3, "distance": 0.4, "utility_score": 0.5},
    ]
    ranked = rules.rank_candidates(candidates)
    assert [c["id"] for c in ranked] == [2, 1, 3]
    for item in ranked:
        assert item["utility_factor"] == pytest.approx(1.0)


def test_rank_candidates_utility_changes_order_and_is_stable() -> None:
    candidates = [
        {"id": 1, "distance": 0.2, "utility_score": 0.1},   # rel 0.8 * 0.8 = 0.64
        {"id": 2, "distance": 0.3, "utility_score": 0.95},  # rel 0.7 * 1.225 = 0.8575
        {"id": 3, "distance": 0.3, "utility_score": 0.95},  # same as 2, stable order after 2
    ]
    ranked = rules.rank_candidates(candidates, lambda_util=0.25)
    assert [c["id"] for c in ranked] == [2, 3, 1]
    assert ranked[0]["final"] == pytest.approx(0.8575, abs=1e-4)
    # 入参未被修改
    assert "final" not in candidates[0]


def test_rank_candidates_lambda_zero_is_pure_relevance_order() -> None:
    candidates = [
        {"id": 1, "distance": 0.2, "utility_score": 0.95},
        {"id": 2, "distance": 0.1, "utility_score": 0.05},
    ]
    ranked = rules.rank_candidates(candidates, lambda_util=0.0)
    assert [c["id"] for c in ranked] == [2, 1]
    assert math.isclose(ranked[0]["final"], 0.9)


def test_rank_candidates_handles_missing_or_bad_distances() -> None:
    candidates = [
        {"id": 1},
        {"id": 2, "distance": None},
        {"id": 3, "distance": 0.0},
        {"id": 4, "relevance": 0.5, "utility_score": 0.5},
    ]
    ranked = rules.rank_candidates(candidates)
    assert ranked[0]["id"] == 3
    assert ranked[1]["id"] == 4
    assert {c["id"] for c in ranked[2:]} == {1, 2}


def test_rrf_fuse_formula_and_tie_break() -> None:
    vector = [
        {"memory_type": "agent_memory", "source_id": 1},
        {"memory_type": "agent_memory", "source_id": 2},
    ]
    fts = [
        {"memory_type": "agent_memory", "source_id": 2},
        {"memory_type": "agent_memory", "source_id": 3},
    ]
    fused = rules.rrf_fuse({"vector": vector}, k=60)
    assert fused[0]["key"] == "agent_memory:1"
    assert fused[0]["rrf_score"] == pytest.approx(1 / 61)

    fused_both = rules.rrf_fuse(
        {"vector": vector, "fts": fts},
        k=60,
        weights={"vector": 1.0, "fts": 0.8},
    )
    # id=2 两路都命中，排第一
    assert fused_both[0]["key"] == "agent_memory:2"
    assert fused_both[0]["ranks"] == {"vector": 2, "fts": 1}
    assert fused_both[0]["rrf_score"] == pytest.approx(1.0 / 62 + 0.8 / 61)
    # 同分（id=1 与 id=3：1/61 vs 0.8/62）按公式排序，不相等
    scores = {entry["key"]: entry["rrf_score"] for entry in fused_both}
    assert scores["agent_memory:1"] == pytest.approx(1 / 61)
    assert scores["agent_memory:3"] == pytest.approx(0.8 / 62)
    # 多次调用确定性一致
    assert fused_both == rules.rrf_fuse(
        {"vector": vector, "fts": fts}, k=60, weights={"vector": 1.0, "fts": 0.8}
    )
