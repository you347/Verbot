"""Coding 评测集加载与校验（纯逻辑 + 只读 JSON）。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.core.eval_cases import EvalCase, load_cases

from evals import coding_checks

EVALS_DIR = Path(__file__).resolve().parent
CODING_SEED_PATH = EVALS_DIR / "seed_cases_coding.json"
CODING_OUT_DEFAULT = EVALS_DIR / "out" / "coding-results.json"
CODING_CATEGORIES = (
    "coding_bugfix",
    "coding_patch",
    "coding_feature",
    "coding_search",
)
CASE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
MIN_CODING_CASES = 3
MAX_CODING_CASES = 10


def driver_for_case(case: EvalCase) -> str:
    if case.category in CODING_CATEGORIES:
        return "coding"
    raise ValueError(f"未知 coding 分类（{case.category}）")


def load_coding_cases(path: str | Path = CODING_SEED_PATH) -> list[EvalCase]:
    return load_cases(path)


def validate_coding_cases(cases: Sequence[EvalCase]) -> list[str]:
    """返回全部校验错误（空列表=通过）；不静默剔除用例。"""
    errors: list[str] = []
    if not MIN_CODING_CASES <= len(cases) <= MAX_CODING_CASES:
        errors.append(
            f"coding 用例总量 {len(cases)} 不在 {MIN_CODING_CASES}~{MAX_CODING_CASES} 区间"
        )
    seen: set[str] = set()
    for index, case in enumerate(cases):
        prefix = f"case[{index}]"
        if not CASE_ID_PATTERN.match(case.case_id):
            errors.append(f"{prefix}: case_id 需为 kebab-case（{case.case_id}）")
        if case.case_id in seen:
            errors.append(f"{prefix}: case_id 重复（{case.case_id}）")
        seen.add(case.case_id)
        if case.category not in CODING_CATEGORIES:
            errors.append(f"{prefix}: 未知 coding 分类（{case.category}）")
        if case.tier != "live":
            errors.append(f"{prefix}: coding 用例 tier 必须为 live")
        if case.case_id not in coding_checks.CHECK_SCRIPTS:
            errors.append(f"{prefix}: 缺少行为校验脚本（{case.case_id}）")
        context = case.context if isinstance(case.context, Mapping) else {}
        if context.get("fixture") != "coding_eval":
            errors.append(f"{prefix}: context.fixture 需为 coding_eval")
        expect = case.expect if isinstance(case.expect, Mapping) else {}
        if not isinstance(expect.get("completion"), bool):
            errors.append(f"{prefix}: expect.completion 需为布尔")
        groups: Any = expect.get("require_tool_groups")
        if not isinstance(groups, list) or not groups:
            errors.append(f"{prefix}: expect.require_tool_groups 需为非空数组")
        else:
            for group_index, group in enumerate(groups):
                if (
                    not isinstance(group, list)
                    or not group
                    or not all(isinstance(item, str) and item.strip() for item in group)
                ):
                    errors.append(
                        f"{prefix}: require_tool_groups[{group_index}] 需为非空字符串数组"
                    )
    return errors


def suite_cases() -> list[EvalCase]:
    cases = load_coding_cases()
    errors = validate_coding_cases(cases)
    if errors:
        raise ValueError("coding 评测集校验失败：\n" + "\n".join(errors))
    return cases
