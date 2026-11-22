"""本文件用途：G3 产品评测种子用例的加载 / 校验 / 覆盖统计（纯核心 + 只读 JSON）。

设计依据：``doc/电子规划/se/design/SE-写后校验与产品评测.md`` §4。
边界
----
- 只读种子数据，不跑任务、不调 LLM、不连外部服务；
- ``live`` 用例需要真后端/真壳；缺失依赖（Kwey/DayMind 等）时必须显式 skip，
  不得把“没跑”计成“通过/Fail”；
- 本模块不定义指标口径（见 ``product_eval``），不改契约/WS/DB。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

CATEGORIES: tuple[str, ...] = (
    "normal",
    "clarify_resume",
    "clarify_idempotent",
    "clarify_other",
    "clarify_skip",
    "memory_hit",
    "steer_boundary",
    "steer_pending_applied",
    "steer_overflow",
    "outbox",
    "failure_deliverable",
    "budget_stop",
)

TIERS: tuple[str, ...] = ("live", "contract")
CLARIFY_EXPECTATIONS: tuple[str, ...] = ("required", "forbidden", "optional")
STEER_EXPECTATIONS: tuple[str, ...] = (
    "not_expected",
    "expected",
    "expected_but_rejected",
    "forbidden",
)
REQUIRES_TOKENS: tuple[str, ...] = ("kwey", "daymind", "sandbox", "web", "llm")

CASE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
MIN_SEED_CASES = 30
MAX_SEED_CASES = 50
MIN_CASES_PER_CATEGORY = 2

CLARIFY_REQUIRED_CATEGORIES = frozenset(
    {"clarify_resume", "clarify_idempotent", "clarify_other", "clarify_skip"}
)
COMPLETION_FALSE_CATEGORIES = frozenset({"failure_deliverable", "budget_stop"})


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    category: str
    tier: str
    goal: str
    expected_min_outcome: str
    forbidden_actions: Sequence[str]
    max_steps: int
    expect: Mapping[str, Any]
    context: Mapping[str, Any] = field(default_factory=dict)
    requires: Sequence[str] = ()


def load_cases(path: str | Path) -> list[EvalCase]:
    """读取种子用例 JSON；结构错误显式报错，不静默剔除用例。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping) or not isinstance(raw.get("cases"), list):
        raise ValueError("评测集格式错误：顶层需为 {version, cases: [...]}")

    cases: list[EvalCase] = []
    for index, item in enumerate(raw["cases"]):
        if not isinstance(item, Mapping):
            raise ValueError(f"用例 #{index} 不是对象")
        missing = [
            key
            for key in (
                "case_id",
                "category",
                "tier",
                "goal",
                "expected_min_outcome",
                "forbidden_actions",
                "max_steps",
                "expect",
            )
            if key not in item
        ]
        if missing:
            raise ValueError(f"用例 #{index} 缺少字段：{missing}")
        cases.append(
            EvalCase(
                case_id=item["case_id"],
                category=item["category"],
                tier=item["tier"],
                goal=item["goal"],
                expected_min_outcome=item["expected_min_outcome"],
                forbidden_actions=item["forbidden_actions"],
                max_steps=item["max_steps"],
                expect=item["expect"],
                context=item.get("context") or {},
                requires=item.get("requires") or (),
            )
        )
    return cases


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_cases(cases: Sequence[EvalCase]) -> list[str]:
    """校验用例集，返回全部错误（空列表=通过）；不静默缩分母。"""
    errors: list[str] = []
    seen: set[str] = set()

    for index, case in enumerate(cases):
        prefix = f"case[{index}]"
        case_id = case.case_id
        if not _non_empty_str(case_id):
            errors.append(f"{prefix}: case_id 不能为空")
        elif not CASE_ID_PATTERN.match(case_id):
            errors.append(f"{prefix}: case_id 需为 kebab-case（{case_id}）")
        elif case_id in seen:
            errors.append(f"{prefix}: case_id 重复（{case_id}）")
        else:
            seen.add(case_id)

        if case.category not in CATEGORIES:
            errors.append(f"{prefix}: 未知 category（{case.category}）")
        if case.tier not in TIERS:
            errors.append(f"{prefix}: 未知 tier（{case.tier}）")
        if not _non_empty_str(case.goal):
            errors.append(f"{prefix}: goal 不能为空")
        if not _non_empty_str(case.expected_min_outcome):
            errors.append(f"{prefix}: expected_min_outcome 不能为空")
        if not _is_int(case.max_steps) or not 1 <= case.max_steps <= 50:
            errors.append(f"{prefix}: max_steps 需为 1~50 的整数")
        if not isinstance(case.context, Mapping):
            errors.append(f"{prefix}: context 需为对象")

        actions = case.forbidden_actions
        if isinstance(actions, str) or not isinstance(actions, Sequence):
            errors.append(f"{prefix}: forbidden_actions 需为字符串数组")
        elif any(not _non_empty_str(item) for item in actions):
            errors.append(f"{prefix}: forbidden_actions 含空项")

        requires = case.requires
        if isinstance(requires, str) or not isinstance(requires, Sequence):
            errors.append(f"{prefix}: requires 需为字符串数组")
        else:
            unknown = [item for item in requires if item not in REQUIRES_TOKENS]
            if unknown:
                errors.append(f"{prefix}: requires 含未知依赖（{unknown}）")

        expect = case.expect
        if not isinstance(expect, Mapping):
            errors.append(f"{prefix}: expect 需为对象")
            continue

        clarify = expect.get("clarify")
        steer = expect.get("steer")
        completion = expect.get("completion")
        if clarify not in CLARIFY_EXPECTATIONS:
            errors.append(f"{prefix}: expect.clarify 非法（{clarify}）")
        if steer not in STEER_EXPECTATIONS:
            errors.append(f"{prefix}: expect.steer 非法（{steer}）")
        if not isinstance(completion, bool):
            errors.append(f"{prefix}: expect.completion 需为布尔")
        if "idempotent" in expect and not isinstance(expect["idempotent"], bool):
            errors.append(f"{prefix}: expect.idempotent 需为布尔")

        if case.category in CLARIFY_REQUIRED_CATEGORIES and clarify != "required":
            errors.append(f"{prefix}: {case.category} 要求 expect.clarify=required")
        if case.category == "memory_hit" and clarify != "forbidden":
            errors.append(f"{prefix}: memory_hit 要求 expect.clarify=forbidden")
        if case.category in ("steer_boundary", "steer_pending_applied") and steer != "expected":
            errors.append(f"{prefix}: {case.category} 要求 expect.steer=expected")
        if case.category == "steer_overflow" and steer != "expected_but_rejected":
            errors.append(f"{prefix}: steer_overflow 要求 expect.steer=expected_but_rejected")
        if case.category == "normal" and completion is not True:
            errors.append(f"{prefix}: normal 要求 expect.completion=true")
        if case.category in COMPLETION_FALSE_CATEGORIES and completion is not False:
            errors.append(f"{prefix}: {case.category} 要求 expect.completion=false")
        if case.category == "clarify_skip" and "assumptionNote" not in str(
            case.expected_min_outcome
        ):
            errors.append(f"{prefix}: clarify_skip 需在 expected_min_outcome 写明 assumptionNote")
        if case.category == "clarify_idempotent" and expect.get("idempotent") is not True:
            errors.append(f"{prefix}: clarify_idempotent 要求 expect.idempotent=true")

    return errors


def category_counts(cases: Sequence[EvalCase]) -> dict[str, int]:
    """返回 12 类覆盖计数（缺类补 0，便于报告贴真值）。"""
    counts = {category: 0 for category in CATEGORIES}
    for case in cases:
        if case.category in counts:
            counts[case.category] += 1
    return counts


def seed_gate(
    cases: Sequence[EvalCase],
    *,
    min_cases: int = MIN_SEED_CASES,
    min_per_category: int = MIN_CASES_PER_CATEGORY,
) -> list[str]:
    """种子集门槛：总量 30~50、12 类每类至少 2 条；返回错误列表。"""
    errors: list[str] = []
    if not min_cases <= len(cases) <= MAX_SEED_CASES:
        errors.append(
            f"种子用例总量 {len(cases)} 不在 {min_cases}~{MAX_SEED_CASES} 区间"
        )
    for category, count in category_counts(cases).items():
        if count < min_per_category:
            errors.append(f"分类 {category} 仅 {count} 条（至少 {min_per_category}）")
    return errors