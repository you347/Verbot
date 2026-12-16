"""D3-1 评测集（团队/交付）加载、校验与 suite 选择（纯逻辑 + 只读 JSON）。

与 WB-1 的关系
--------------
- 复用 ``app.core.eval_cases.EvalCase`` / ``load_cases``（只读导入，不改 ``app/**``）；
- WB-1 种子集（``seed_cases.json``，12 类）保持不动；D3 用例单独成集
  （``seed_team_delivery.json``），由 ``--suite wb1|d3|all`` 选择；
- D3 分类不在 WB-1 的 12 类枚举内，因此校验放在本模块（不扩生产枚举）。

分类与 driver
-------------
- ``team_happy`` / ``team_partial`` / ``team_critical`` / ``team_stop`` → ``team``；
- ``delivery_office`` / ``delivery_path_denied`` → ``delivery``。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from app.core.eval_cases import EvalCase, load_cases

from evals import coding_cases, delivery_driver, team_driver

EVALS_DIR = Path(__file__).resolve().parent
WB1_SEED_PATH = EVALS_DIR / "seed_cases.json"
D3_SEED_PATH = EVALS_DIR / "seed_team_delivery.json"
D3_OUT_DEFAULT = EVALS_DIR / "out" / "d3-results.json"
ALL_OUT_DEFAULT = EVALS_DIR / "out" / "all-results.json"

SUITES = ("wb1", "d3", "all", "coding")
TEAM_CATEGORIES = ("team_happy", "team_partial", "team_critical", "team_stop")
DELIVERY_CATEGORIES = ("delivery_office", "delivery_path_denied")
D3_CATEGORIES = TEAM_CATEGORIES + DELIVERY_CATEGORIES
MIN_D3_CASES = 6
MAX_D3_CASES = 12
CASE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_FORBIDDEN_CONTEXT_KEYS = ("token", "password", "secret", "api_key", "apikey", "authorization")


def driver_for_case(case: EvalCase) -> str:
    """D3 用例 → driver（team/delivery）；未知分类抛 ValueError。"""
    if case.category in TEAM_CATEGORIES:
        return "team"
    if case.category in DELIVERY_CATEGORIES:
        return "delivery"
    raise ValueError(f"未知 D3 分类（{case.category}）")


def load_d3_cases(path: str | Path = D3_SEED_PATH) -> list[EvalCase]:
    return load_cases(path)


def _safe_keys(value: Any, prefix: str = "") -> list[str]:
    """递归找疑似密钥字段名（只查键名，不读值）。"""
    hits: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).lower()
            if "budget" in lowered:
                continue  # token_budget 是正常字段，不是密钥
            if any(token in lowered for token in _FORBIDDEN_CONTEXT_KEYS):
                hits.append(f"{prefix}{key}")
            hits.extend(_safe_keys(item, f"{prefix}{key}."))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            hits.extend(_safe_keys(item, f"{prefix}[{index}]."))
    return hits


def validate_d3_cases(cases: Sequence[EvalCase]) -> list[str]:
    """D3 用例集校验；返回全部错误（空=通过），不静默缩分母。"""
    errors: list[str] = []
    if not MIN_D3_CASES <= len(cases) <= MAX_D3_CASES:
        errors.append(f"D3 用例总量 {len(cases)} 不在 {MIN_D3_CASES}~{MAX_D3_CASES} 区间")
    seen: set[str] = set()
    categories: set[str] = set()
    for index, case in enumerate(cases):
        prefix = f"case[{index}]"
        if not CASE_ID_PATTERN.match(case.case_id):
            errors.append(f"{prefix}: case_id 需为 kebab-case（{case.case_id}）")
        if case.case_id in seen:
            errors.append(f"{prefix}: case_id 重复（{case.case_id}）")
        seen.add(case.case_id)
        if case.category not in D3_CATEGORIES:
            errors.append(f"{prefix}: 未知 D3 分类（{case.category}）")
            continue
        categories.add(case.category)
        if case.tier != "live":
            errors.append(f"{prefix}: D3 用例 tier 必须为 live")
        expect = case.expect if isinstance(case.expect, Mapping) else {}
        if not isinstance(expect.get("completion"), bool):
            errors.append(f"{prefix}: expect.completion 需为布尔")
        hits = _safe_keys(case.context)
        if hits:
            errors.append(f"{prefix}: context 含疑似密钥字段 {hits}")
        try:
            if case.category in TEAM_CATEGORIES:
                spec = team_driver.build_team_spec(case)
                if spec.member_count != 3:
                    errors.append(f"{prefix}: 本批判例固定 3 成员（当前 {spec.member_count}）")
            else:
                delivery_driver.delivery_spec(case)
            if case.category == "delivery_path_denied":
                if delivery_driver.DENIED_PLACEHOLDER not in case.goal:
                    errors.append(f"{prefix}: goal 需含 {delivery_driver.DENIED_PLACEHOLDER}")
        except ValueError as exc:
            errors.append(f"{prefix}: {exc}")
    missing = [category for category in D3_CATEGORIES if category not in categories]
    if missing:
        errors.append(f"缺少 D3 分类：{missing}")
    return errors


def suite_cases(suite: str) -> list[EvalCase]:
    """按 suite 选区；D3 集加载即校验（错误显式抛出）。"""
    if suite not in SUITES:
        raise ValueError(f"未知 suite（{suite}；可选 {SUITES}）")
    if suite == "wb1":
        return load_cases(WB1_SEED_PATH)
    if suite == "coding":
        return coding_cases.suite_cases()
    d3_cases = load_d3_cases()
    errors = validate_d3_cases(d3_cases)
    if errors:
        raise ValueError("D3 评测集校验失败：\n" + "\n".join(errors))
    if suite == "d3":
        return d3_cases
    return load_cases(WB1_SEED_PATH) + d3_cases


def default_out_path(suite: str) -> Path:
    if suite == "d3":
        return D3_OUT_DEFAULT
    if suite == "coding":
        return coding_cases.CODING_OUT_DEFAULT
    if suite == "all":
        return ALL_OUT_DEFAULT
    return EVALS_DIR / "out" / "live-results.json"