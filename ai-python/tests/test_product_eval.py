"""本文件用途：SE 产品评测指标纯核心（app/core/product_eval.py）单测。

覆盖：
- 空集、混合用例的完成率/平均步数/返工率/介入率/假完成计数/token 均值；
- 非法用例（空 case_id、负步数/负 token）显式报错，不静默剔除；
- G3 门槛判定：通过、逐项失败原因（含假完成 > 0 即失败）。

纯函数用例：无网络、无 LLM、无 IO。
"""

from __future__ import annotations

import pytest

from app.core.product_eval import (
    EvalCaseResult,
    EvalThresholds,
    compute_metrics,
    evaluate_gate,
    validate_case_result,
)


def test_empty_results_yield_zero_metrics() -> None:
    metrics = compute_metrics([])
    assert metrics.total == 0
    assert metrics.completion_rate == 0.0
    assert metrics.avg_steps == 0.0
    assert metrics.avg_tokens is None


def test_mixed_results_metrics() -> None:
    cases = [
        EvalCaseResult("c1", completed=True, steps=4),
        EvalCaseResult("c2", completed=True, steps=6, rework=1, interventions=1, tokens=1200),
        EvalCaseResult("c3", completed=False, steps=8, rework=2, interventions=3, tokens=800),
        EvalCaseResult("c4", completed=True, steps=2, fake_completion=True),
    ]
    metrics = compute_metrics(cases)
    assert metrics.total == 4
    assert metrics.completed == 3
    assert metrics.completion_rate == pytest.approx(0.75)
    assert metrics.avg_steps == pytest.approx(5.0)
    assert metrics.rework_rate == pytest.approx(0.5)
    assert metrics.intervention_rate == pytest.approx(0.5)
    assert metrics.fake_completion_count == 1
    assert metrics.avg_tokens == pytest.approx(1000.0)


def test_invalid_cases_raise_instead_of_shrinking_denominator() -> None:
    with pytest.raises(ValueError, match="评测用例非法"):
        compute_metrics([EvalCaseResult("", completed=True, steps=1)])
    with pytest.raises(ValueError, match="steps"):
        compute_metrics([EvalCaseResult("c1", completed=True, steps=-1)])
    with pytest.raises(ValueError, match="tokens"):
        compute_metrics([EvalCaseResult("c1", completed=True, steps=1, tokens=-5)])


def test_validate_case_result_reports_all_errors() -> None:
    errors = validate_case_result(EvalCaseResult("", completed=True, steps=-2, rework=-1))
    assert len(errors) == 3


def test_gate_passes_when_thresholds_met() -> None:
    metrics = compute_metrics(
        [
            EvalCaseResult("c1", completed=True, steps=4),
            EvalCaseResult("c2", completed=True, steps=6, rework=1, interventions=1),
        ]
    )
    decision = evaluate_gate(
        metrics,
        EvalThresholds(
            min_completion_rate=0.8,
            max_avg_steps=8,
            max_rework_rate=0.5,
            max_intervention_rate=0.6,
            max_fake_completion=0,
        ),
    )
    assert decision.passed is True
    assert decision.failures == ()


def test_gate_fails_with_named_reasons_including_fake_completion() -> None:
    metrics = compute_metrics(
        [
            EvalCaseResult("c1", completed=False, steps=12, rework=2),
            EvalCaseResult("c2", completed=True, steps=10, fake_completion=True),
        ]
    )
    decision = evaluate_gate(
        metrics,
        EvalThresholds(
            min_completion_rate=0.9,
            max_avg_steps=8,
            max_rework_rate=0.1,
            max_intervention_rate=0.0,
            max_fake_completion=0,
        ),
    )
    assert decision.passed is False
    joined = "\n".join(decision.failures)
    assert "completion_rate" in joined
    assert "avg_steps" in joined
    assert "rework_rate" in joined
    assert "fake_completion_count=1" in joined

def test_fake_completion_requires_completed_case() -> None:
    """口径：假完成 = 宣称完成但未交付；completed=False 再标 fake 属于非法用例。"""
    errors = validate_case_result(
        EvalCaseResult("c1", completed=False, steps=1, fake_completion=True)
    )
    assert any("fake_completion" in e for e in errors)
    with pytest.raises(ValueError, match="fake_completion"):
        compute_metrics([EvalCaseResult("c1", completed=False, steps=1, fake_completion=True)])
