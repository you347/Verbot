"""本文件用途：完成闸「允许重试覆盖」规则单测（2026-12-13）。

背景：任务 #39 中模型一次 `code_exec` 失败、随后重试成功；一次 `todo` 失败、
随后重试成功，但旧失败记录仍让整个任务被判 error。用户确认口径：
**同一工具的下一次执行成功时，允许覆盖此前的失败阻断**，审计记录保留。

覆盖：
1. ``supersede_retried_failures``：工具自报失败 + 下一次 verified/skipped → 覆盖；
   下一次仍 failed / unverified、或成功的是别的工具 → 不覆盖。
2. ``_retry_recovered_plan_failures``：failed 计划步 + 同工具下一次 done → 不阻断；
   下一次不是 done / 成功发生在失败之前 / 无后续同工具执行 → 仍阻断。

全部为纯函数用例：零网络、零 LLM、零文件 IO。
"""

from __future__ import annotations

from app.core.verify import VerificationResult, supersede_retried_failures
from app.core.orchestrator import _retry_recovered_plan_failures


def _result(tool: str, status: str, reason: str = "") -> VerificationResult:
    return VerificationResult(tool=tool, status=status, reason=reason)


def test_self_reported_failure_superseded_by_next_success() -> None:
    rows = [
        _result("code_exec", "failed", "工具自报失败：沙箱执行失败（退出码 1）"),
        _result("code_exec", "skipped", "exec 只读执行：产出目录无变化"),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.status for row in kept] == ["skipped"]


def test_failure_kept_when_next_attempt_fails_again() -> None:
    rows = [
        _result("code_exec", "failed", "工具自报失败：沙箱执行失败（退出码 1）"),
        _result("code_exec", "failed", "工具自报失败：沙箱执行失败（退出码 2）"),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.status for row in kept] == ["failed", "failed"]


def test_failure_kept_when_next_attempt_unverified() -> None:
    rows = [
        _result("file_write", "failed", "工具自报失败：写入被拒"),
        _result("file_write", "unverified", "回读复核未通过"),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.status for row in kept] == ["failed", "unverified"]


def test_probe_failure_is_never_superseded() -> None:
    rows = [
        _result("file_write", "failed", "回读复核未通过"),
        _result("file_write", "skipped", "无需复核"),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.status for row in kept] == ["failed", "skipped"]


def test_success_of_other_tool_does_not_supersede() -> None:
    rows = [
        _result("code_exec", "failed", "工具自报失败：退出码 1"),
        _result("file_read", "verified"),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.tool for row in kept] == ["code_exec", "file_read"]


def test_multiple_failures_superseded_by_later_same_tool_success() -> None:
    """连续两次 apply_patch 失败后第三次成功修复：两次失败都应被覆盖。"""
    rows = [
        _result("apply_patch", "failed", "工具自报失败：hunk 不匹配"),
        _result("apply_patch", "failed", "工具自报失败：hunk 不匹配"),
        VerificationResult("apply_patch", "verified", "回读一致", {"path": r"C:\ws\a.py"}),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.status for row in kept] == ["verified"]


def test_failed_patch_superseded_by_same_path_verified_edit() -> None:
    """coding-patch-slugify-001：apply_patch 失败后 file_edit 成功修复同一文件。"""
    target = r"C:\ws\slugify.py"
    rows = [
        VerificationResult(
            "apply_patch", "failed", "工具自报失败：补丁上下文不匹配", {"path": target}
        ),
        VerificationResult(
            "file_edit", "verified", "回读一致", {"path": target, "size": 120}
        ),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.tool for row in kept] == ["file_edit"]


def test_failed_write_kept_when_other_tool_fixes_different_path() -> None:
    rows = [
        VerificationResult(
            "apply_patch", "failed", "工具自报失败：补丁不匹配", {"path": r"C:\ws\a.py"}
        ),
        VerificationResult(
            "file_edit", "verified", "回读一致", {"path": r"C:\ws\b.py"}
        ),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.tool for row in kept] == ["apply_patch", "file_edit"]


def test_failed_write_without_path_evidence_not_superseded_by_other_tool() -> None:
    rows = [
        _result("apply_patch", "failed", "工具自报失败：补丁不匹配"),
        VerificationResult("file_edit", "verified", "回读一致", {"path": r"C:\ws\a.py"}),
    ]
    kept = supersede_retried_failures(rows)
    assert [row.tool for row in kept] == ["apply_patch", "file_edit"]


def test_plan_failure_superseded_by_next_same_tool_done() -> None:
    plan = [
        {"order": 2, "tool": "todo", "status": "failed", "evidence_step_order": 25},
        {"order": 5, "tool": "todo", "status": "done", "evidence_step_order": 27},
    ]
    assert _retry_recovered_plan_failures(plan) == []


def test_plan_failure_kept_when_next_same_tool_not_done() -> None:
    plan = [
        {"order": 2, "tool": "code_exec", "status": "failed", "evidence_step_order": 11},
        {"order": 8, "tool": "code_exec", "status": "extra", "evidence_step_order": 13},
    ]
    blockers = _retry_recovered_plan_failures(plan)
    assert [row["order"] for row in blockers] == [2]


def test_plan_failure_kept_when_success_precedes_failure() -> None:
    plan = [
        {"order": 1, "tool": "todo", "status": "done", "evidence_step_order": 7},
        {"order": 2, "tool": "todo", "status": "failed", "evidence_step_order": 25},
    ]
    blockers = _retry_recovered_plan_failures(plan)
    assert [row["order"] for row in blockers] == [2]


def test_plan_failure_kept_without_later_same_tool() -> None:
    plan = [
        {"order": 1, "tool": "file_search", "status": "failed", "evidence_step_order": 2},
    ]
    blockers = _retry_recovered_plan_failures(plan)
    assert [row["order"] for row in blockers] == [1]


def test_resolve_completion_gate_drops_superseded_failure_from_blockers() -> None:
    """任务 16 回归：已由同路径 file_edit 修复的 apply_patch 失败不得再判 error。"""
    from app.core.verify import resolve_completion_gate

    target = r"C://ws//sample-notes.md"
    rows = [
        VerificationResult("apply_patch", "failed", "工具自报失败：补丁中没有可应用的 @@ hunk", {"path": target}),
        VerificationResult("file_edit", "verified", "回读一致", {"path": target}),
        VerificationResult("file_write", "verified", "回读一致", {"path": r"C://ws//report.md"}),
    ]
    decision, blockers = resolve_completion_gate(rows)
    assert decision.completed is True
    assert blockers == []


def test_resolve_completion_gate_keeps_unresolved_failure() -> None:
    from app.core.verify import resolve_completion_gate

    rows = [
        VerificationResult("apply_patch", "failed", "工具自报失败：补丁不匹配", {"path": r"C://ws//a.md"}),
        VerificationResult("file_edit", "verified", "回读一致", {"path": r"C://ws//b.md"}),
    ]
    decision, blockers = resolve_completion_gate(rows)
    assert decision.completed is False
    assert [item["tool"] for item in blockers] == ["apply_patch"]
