"""本文件用途：种子评测集加载 / 校验 / 覆盖门槛（app/core/eval_cases.py）单测。

覆盖：
- 种子文件真实可加载，12 类各 3 条、总量 30~50、tier=live；
- 非法用例显式报错（重复 id、未知分类/层级、非法枚举、分类不变式）；
- 加载器对结构错误显式抛错，不静默剔除；
- seed_gate 抓总量不足与分类缺口。

纯函数 + 只读 JSON：零网络、零 LLM、零外部服务。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.eval_cases import (
    CATEGORIES,
    EvalCase,
    MIN_SEED_CASES,
    category_counts,
    load_cases,
    seed_gate,
    validate_cases,
)

SEED_PATH = Path(__file__).resolve().parents[1] / "evals" / "seed_cases.json"


def _case(**overrides):
    base = {
        "case_id": "case-001",
        "category": "normal",
        "tier": "live",
        "goal": "完成一个任务",
        "expected_min_outcome": "给出可核对的产出",
        "forbidden_actions": ("不得虚报",),
        "max_steps": 5,
        "expect": {"clarify": "optional", "steer": "not_expected", "completion": True},
    }
    base.update(overrides)
    return EvalCase(**base)


def test_seed_cases_load_and_pass_gate() -> None:
    cases = load_cases(SEED_PATH)
    assert validate_cases(cases) == []
    assert seed_gate(cases) == []
    assert len(cases) >= MIN_SEED_CASES
    assert len({case.case_id for case in cases}) == len(cases)
    assert all(case.tier == "live" for case in cases)


def test_seed_covers_all_twelve_categories_evenly() -> None:
    cases = load_cases(SEED_PATH)
    counts = category_counts(cases)
    assert set(counts) == set(CATEGORIES)
    assert all(count == 3 for count in counts.values()), counts


def test_duplicate_case_id_is_reported() -> None:
    errors = validate_cases([_case(), _case()])
    assert any("重复" in error for error in errors)


def test_unknown_category_and_tier_are_reported() -> None:
    errors = validate_cases([_case(category="mystery", tier="prod")])
    joined = "\n".join(errors)
    assert "未知 category" in joined
    assert "未知 tier" in joined


def test_invalid_step_budget_is_reported() -> None:
    for bad in (0, 51, True, "5"):
        errors = validate_cases([_case(max_steps=bad)])
        assert any("max_steps" in error for error in errors), bad


def test_invalid_expect_enums_are_reported() -> None:
    errors = validate_cases(
        [_case(expect={"clarify": "sometimes", "steer": "maybe", "completion": "yes"})]
    )
    joined = "\n".join(errors)
    assert "expect.clarify" in joined
    assert "expect.steer" in joined
    assert "expect.completion" in joined


def test_category_invariants_are_enforced() -> None:
    memory = validate_cases(
        [_case(category="memory_hit", expect={"clarify": "required", "steer": "not_expected", "completion": True})]
    )
    assert any("memory_hit" in error for error in memory)

    skip = validate_cases(
        [
            _case(
                category="clarify_skip",
                expected_min_outcome="跳过澄清直接执行",
                expect={"clarify": "required", "steer": "not_expected", "completion": True},
            )
        ]
    )
    assert any("assumptionNote" in error for error in skip)

    idem = validate_cases(
        [
            _case(
                category="clarify_idempotent",
                expect={"clarify": "required", "steer": "not_expected", "completion": True},
            )
        ]
    )
    assert any("idempotent" in error for error in idem)

    failure = validate_cases(
        [_case(category="failure_deliverable")]
    )
    assert any("completion=false" in error for error in failure)

    overflow = validate_cases(
        [_case(category="steer_overflow", expect={"clarify": "optional", "steer": "expected", "completion": True})]
    )
    assert any("expected_but_rejected" in error for error in overflow)


def test_unknown_requires_token_is_reported() -> None:
    errors = validate_cases([_case(requires=("kwey", "magic"))])
    assert any("requires" in error for error in errors)


def test_loader_rejects_broken_structures(tmp_path: Path) -> None:
    bad_top = tmp_path / "bad-top.json"
    bad_top.write_text(json.dumps({"cases": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="顶层"):
        load_cases(bad_top)

    missing = tmp_path / "missing.json"
    missing.write_text(json.dumps({"cases": [{"case_id": "x"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="缺少字段"):
        load_cases(missing)

    not_object = tmp_path / "not-object.json"
    not_object.write_text(json.dumps({"cases": ["x"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="不是对象"):
        load_cases(not_object)


def test_seed_gate_reports_size_and_category_gaps() -> None:
    errors = seed_gate([_case()])
    joined = "\n".join(errors)
    assert "30~50" in joined
    assert "分类 normal 仅 1 条" in joined
    assert "clarify_resume 仅 0 条" in joined


def test_category_counts_zero_fills_missing_categories() -> None:
    counts = category_counts([_case()])
    assert counts["normal"] == 1
    assert counts["budget_stop"] == 0
    assert len(counts) == len(CATEGORIES)