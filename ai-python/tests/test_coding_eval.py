"""Coding 工具闭环评测集单测（离线：不调 LLM、不连后端）。"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from evals import coding_cases, coding_checks, d3_cases, run_live


def test_coding_seed_loads_and_validates() -> None:
    cases = coding_cases.suite_cases()
    assert [case.case_id for case in cases] == [
        "coding-fix-discount-001",
        "coding-patch-slugify-001",
        "coding-create-mathutils-001",
        "coding-search-billing-001",
    ]
    assert all(case.category in coding_cases.CODING_CATEGORIES for case in cases)
    assert all(coding_cases.driver_for_case(case) == "coding" for case in cases)
    assert d3_cases.default_out_path("coding") == coding_cases.CODING_OUT_DEFAULT


def test_coding_validation_rejects_bad_cases() -> None:
    cases = coding_cases.load_coding_cases()
    bad_category = replace(cases[0], category="coding_unknown")
    errors = coding_cases.validate_coding_cases([bad_category, *cases[1:]])
    assert any("未知 coding 分类" in error for error in errors)
    bad_groups = replace(cases[0], expect={"completion": True, "require_tool_groups": []})
    errors = coding_cases.validate_coding_cases([bad_groups, *cases[1:]])
    assert any("require_tool_groups" in error for error in errors)


def test_plan_suite_coding_all_runnable(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_live.main(["--plan", "--json", "--suite", "coding"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["suite"] == "coding"
    assert payload["summary"]["total"] == 4
    assert payload["summary"]["runnable"] == 4
    assert all(entry["driver"] == "coding" for entry in payload["plan"])


def test_template_workspace_buggy_fails_checks(tmp_path: Path) -> None:
    for case_id in coding_checks.supported_case_ids():
        workspace = coding_checks.prepare_workspace(case_id, dest=tmp_path / case_id)
        result = coding_checks.run_workspace_checks(case_id, workspace)
        assert result["passed"] is False, case_id


def test_solved_workspaces_pass_checks(tmp_path: Path) -> None:
    # 1) discount bugfix
    ws = coding_checks.prepare_workspace(
        "coding-fix-discount-001", dest=tmp_path / "discount"
    )
    inventory = ws / "inventory.py.txt"
    inventory.write_text(
        inventory.read_text(encoding="utf-8")
        .replace("1 + pct / 100", "1 - pct / 100")
        .replace("cents / 10", "cents / 100"),
        encoding="utf-8",
    )
    assert coding_checks.run_workspace_checks("coding-fix-discount-001", ws)["passed"]

    # 2) slugify patch
    ws = coding_checks.prepare_workspace(
        "coding-patch-slugify-001", dest=tmp_path / "slugify"
    )
    textutil = ws / "textutil.py.txt"
    textutil.write_text(
        textutil.read_text(encoding="utf-8").replace(
            'return text.replace(" ", "-")',
            'return "-".join(text.strip().lower().split())',
        ),
        encoding="utf-8",
    )
    assert coding_checks.run_workspace_checks("coding-patch-slugify-001", ws)["passed"]

    # 3) create mathutils
    ws = coding_checks.prepare_workspace(
        "coding-create-mathutils-001", dest=tmp_path / "mathutils"
    )
    (ws / "mathutils.py.txt").write_text(
        "def clamp(value, low, high):\n"
        "    return max(low, min(high, value))\n\n"
        "def is_even(n):\n"
        "    return n % 2 == 0\n",
        encoding="utf-8",
    )
    assert coding_checks.run_workspace_checks(
        "coding-create-mathutils-001", ws
    )["passed"]

    # 4) search billing fix
    ws = coding_checks.prepare_workspace(
        "coding-search-billing-001", dest=tmp_path / "billing"
    )
    billing = ws / "billing.py.txt"
    billing.write_text(
        billing.read_text(encoding="utf-8").replace(
            "round(price + qty, 2)", "round(price * qty, 2)"
        ),
        encoding="utf-8",
    )
    assert coding_checks.run_workspace_checks("coding-search-billing-001", ws)["passed"]


def test_tool_closure_and_summary() -> None:
    groups = [["file_read", "grep"], ["file_edit", "apply_patch"]]
    assert coding_checks.evaluate_tool_closure(["file_read", "file_edit"], groups)[
        "passed"
    ]
    missing = coding_checks.evaluate_tool_closure(["file_read"], groups)
    assert missing["passed"] is False
    assert missing["missing_groups"] == [["file_edit", "apply_patch"]]

    records = [
        {
            "case_id": "a",
            "status": "executed",
            "task_status": "done",
            "closed": True,
            "steps": 3,
            "tokens_used": 120,
            "tool_closure": {"passed": True},
            "coding_checks": {"passed": True},
        },
        {
            "case_id": "b",
            "status": "executed",
            "task_status": "done",
            "closed": False,
            "steps": 5,
            "tokens_used": 200,
            "tool_closure": {"passed": True},
            "coding_checks": {"passed": False},
        },
    ]
    summary = coding_checks.summarize_coding_results(records)
    assert summary["executed"] == 2
    assert summary["closed"] == 1
    assert summary["closure_rate"] == 0.5
    assert summary["avg_steps"] == 4.0
    assert summary["avg_tokens"] == 160.0
