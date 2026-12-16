"""R-11 验证证据卡 + Office/exec 探针单测。

覆盖
----
- ``VerificationResult.evidence``：短字段、敏感键（token/content/stdout/...）丢弃、
  长字符串截断、旧构造兼容、``to_dict`` 可 JSON 序列化；
- file_write：回读证据含 path/size/sha256_prefix/probe_at；不存在 → failed；
- Office docx/xlsx：真实写入后重新打开校验（存在/可解析/段落或表数/表头）；
  缺失 → failed，损坏（无法解析）→ unverified，表头不一致 → failed；
- exec：声明 expected_path 命中 → verified + 证据；不存在/越界 → failed；
  未声明 → unverified；工具自报失败 → failed；验证过程不执行命令；
- 旧策略接口不回归：exec 未声明仍计入 missing_policies、office_read 跳过。

所有 Office 文件落在 ``tmp_path``，不触碰真实用户工作区；exec 验证不调 Docker/子进程。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from app.core.verify import (
    ProbeResult,
    ToolOutcome,
    VerificationResult,
    VerificationSpec,
    sanitize_evidence,
    verify_side_effect,
)
from app.core.verify_policies import (
    POLICIES,
    missing_policies,
    verification_for_blocked_tool,
    verify_tool_result,
    verify_tool_result_async,
)
from app.tools.office_tools import office_docx_write, office_xlsx_write


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    return root


def _docx_blocks() -> list[dict[str, Any]]:
    return [
        {"type": "heading", "text": "第一章", "level": 1},
        {"type": "paragraph", "text": "正文内容"},
        {"type": "table", "header": True, "rows": [["列A", "列B"], ["1", "2"]]},
    ]


def _xlsx_sheets() -> list[dict[str, Any]]:
    return [
        {"name": "总表", "header": True, "rows": [["名称", "数量"], ["苹果", 3]]},
        {"name": "明细", "rows": [["x"]]},
    ]


def _write_docx(workspace: Path) -> tuple[Path, Any]:
    target = workspace / "报告.docx"
    result = run(
        office_docx_write(
            str(target), _docx_blocks(), title="季度报告", workspace_path=str(workspace)
        )
    )
    assert result.ok, result.message
    return target, result


def _write_xlsx(workspace: Path) -> tuple[Path, Any]:
    target = workspace / "台账.xlsx"
    result = run(
        office_xlsx_write(str(target), _xlsx_sheets(), workspace_path=str(workspace))
    )
    assert result.ok, result.message
    return target, result


# ---------------------------------------------------------------------------
# evidence 字段 / 脱敏 / 兼容
# ---------------------------------------------------------------------------


def test_verify_result_evidence_short_fields_and_sanitized() -> None:
    result = VerificationResult(
        "file_write",
        "verified",
        "ok",
        {
            "path": "a.txt",
            "size": 3,
            "hash": "abc123",
            "probe_at": "2026-11-28T00:00:00+00:00",
            "exit_code": 0,
            "token": "secret-token",
            "password": "p@ss",
            "content": "整篇正文不得进证据",
            "stdout": "命令输出",
            "nested": {"inner": "x"},
            "long_value": "x" * 400,
        },
    )
    assert result.evidence is not None
    assert set(result.evidence) == {
        "path",
        "size",
        "hash",
        "probe_at",
        "exit_code",
        "long_value",
    }
    assert result.evidence["exit_code"] == 0
    assert len(result.evidence["long_value"]) == 300
    assert result.evidence["long_value"].endswith("…")
    # to_dict 拍平后可 JSON 序列化（事件/阻塞项直接可用）
    payload = result.to_dict()
    assert payload["evidence"]["path"] == "a.txt"
    json.dumps(payload, ensure_ascii=False)


def test_verify_result_legacy_construction_is_compatible() -> None:
    legacy = VerificationResult("file_write", "failed", "回读不一致")
    assert legacy.evidence is None
    assert legacy.blocks_completion is True
    assert legacy.to_dict()["evidence"] is None

    with_evidence = VerificationResult(
        "file_write", "verified", "ok", {"size": 1}
    )
    assert with_evidence.evidence == {"size": 1}


def test_verify_probe_evidence_sensitive_keys_are_dropped() -> None:
    spec = VerificationSpec(tool="file_write", mode="write", probe_label="probe")
    result = verify_side_effect(
        spec,
        ToolOutcome(ok=True),
        lambda: ProbeResult(
            True,
            {"path": "x.txt", "size": 1, "api_key": "k", "stdout": "log", "text": "正文"},
            "ok",
        ),
    )
    assert result.status == "verified"
    assert result.evidence == {"path": "x.txt", "size": 1}
    assert sanitize_evidence({"body": "x"}) is None


# ---------------------------------------------------------------------------
# file_write（旧探针补证据字段）
# ---------------------------------------------------------------------------


def test_file_write_evidence_has_short_fields(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hello")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 5},
        call_args={"path": str(target), "content": "hello", "mode": "w"},
    )
    assert result is not None and result.status == "verified"
    assert result.evidence is not None
    assert result.evidence["path"] == str(target)
    assert result.evidence["size"] == 5
    assert result.evidence["actual_size"] == 5
    assert "sha256_prefix" in result.evidence
    assert result.evidence["hash"] == result.evidence["sha256_prefix"]
    assert "probe_at" in result.evidence
    assert "content" not in result.evidence


def test_file_write_missing_file_failed_with_evidence(tmp_path: Path) -> None:
    missing = tmp_path / "absent.txt"
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(missing), "size": 5},
        call_args={"path": str(missing), "content": "hello", "mode": "w"},
    )
    assert result is not None and result.status == "failed"
    assert result.evidence is not None
    assert result.evidence["exists"] is False


# ---------------------------------------------------------------------------
# Office docx 探针
# ---------------------------------------------------------------------------


def test_office_docx_reopen_verified_with_evidence(workspace: Path) -> None:
    target, write_result = _write_docx(workspace)
    result = run(
        verify_tool_result_async(
            "office_docx_write",
            True,
            write_result.message or "",
            write_result.data,
            {"path": str(target), "blocks": _docx_blocks()},
        )
    )
    assert result is not None and result.status == "verified"
    evidence = result.evidence
    assert evidence is not None
    assert evidence["path"] == str(target)
    assert evidence["format"] == "docx"
    assert evidence["size"] > 0
    assert evidence["paragraph_count"] == write_result.data["paragraph_count"]
    assert evidence["table_count"] == 1
    assert evidence["header_checked"] is True
    assert evidence["header_ok"] is True
    assert "probe_at" in evidence
    assert "content" not in evidence

    # 同步入口也支持 Office 写入
    sync_result = verify_tool_result(
        "office_docx_write",
        True,
        write_result.message or "",
        write_result.data,
        {"path": str(target), "blocks": _docx_blocks()},
    )
    assert sync_result is not None and sync_result.status == "verified"


def test_office_docx_missing_file_failed(workspace: Path) -> None:
    missing = workspace / "absent.docx"
    result = run(
        verify_tool_result_async(
            "office_docx_write",
            True,
            "已生成",
            {"path": str(missing), "size": 10},
            {"path": str(missing), "blocks": _docx_blocks()},
        )
    )
    assert result is not None and result.status == "failed"
    assert "不存在" in result.reason
    assert result.evidence is not None and result.evidence["exists"] is False


def test_office_docx_unparsable_is_unverified(workspace: Path) -> None:
    broken = workspace / "broken.docx"
    broken.write_bytes(b"not a zip")
    result = run(
        verify_tool_result_async(
            "office_docx_write",
            True,
            "已生成",
            {"path": str(broken), "size": broken.stat().st_size},
            {"path": str(broken), "blocks": _docx_blocks()},
        )
    )
    assert result is not None
    assert result.status == "unverified"
    assert result.blocks_completion is True


def test_office_docx_header_mismatch_failed(workspace: Path) -> None:
    target, write_result = _write_docx(workspace)
    wrong_blocks = _docx_blocks()
    wrong_blocks[-1]["rows"] = [["列X", "列B"], ["1", "2"]]
    result = run(
        verify_tool_result_async(
            "office_docx_write",
            True,
            write_result.message or "",
            write_result.data,
            {"path": str(target), "blocks": wrong_blocks},
        )
    )
    assert result is not None and result.status == "failed"
    assert "表头" in result.reason


# ---------------------------------------------------------------------------
# Office xlsx 探针
# ---------------------------------------------------------------------------


def test_office_xlsx_reopen_verified_with_evidence(workspace: Path) -> None:
    target, write_result = _write_xlsx(workspace)
    result = run(
        verify_tool_result_async(
            "office_xlsx_write",
            True,
            write_result.message or "",
            write_result.data,
            {"path": str(target), "sheets": _xlsx_sheets()},
        )
    )
    assert result is not None and result.status == "verified"
    evidence = result.evidence
    assert evidence is not None
    assert evidence["format"] == "xlsx"
    assert evidence["sheet_count"] == 2
    assert evidence["sheets"] == ["总表", "明细"]
    assert evidence["header_checked"] is True
    assert evidence["header_ok"] is True
    assert evidence["size"] > 0
    assert "probe_at" in evidence


def test_office_xlsx_missing_file_failed(workspace: Path) -> None:
    missing = workspace / "absent.xlsx"
    result = run(
        verify_tool_result_async(
            "office_xlsx_write",
            True,
            "已生成",
            {"path": str(missing), "size": 10},
            {"path": str(missing), "sheets": _xlsx_sheets()},
        )
    )
    assert result is not None and result.status == "failed"
    assert "不存在" in result.reason


def test_office_xlsx_header_mismatch_failed(workspace: Path) -> None:
    target, write_result = _write_xlsx(workspace)
    wrong_sheets = _xlsx_sheets()
    wrong_sheets[0]["rows"] = [["名称X", "数量"], ["苹果", 3]]
    result = run(
        verify_tool_result_async(
            "office_xlsx_write",
            True,
            write_result.message or "",
            write_result.data,
            {"path": str(target), "sheets": wrong_sheets},
        )
    )
    assert result is not None and result.status == "failed"
    assert "表头" in result.reason


def test_office_read_skips_verification() -> None:
    assert run(verify_tool_result_async("office_read", True, "ok", {}, {})) is None


def test_office_blocked_tool_does_not_block_completion() -> None:
    blocked = verification_for_blocked_tool("office_docx_write", "用户拒绝执行（操作许可）")
    assert blocked is not None
    assert blocked.status == "blocked"
    assert blocked.blocks_completion is False


# ---------------------------------------------------------------------------
# exec 声明式交付物（只读检查，不执行命令）
# ---------------------------------------------------------------------------


def _exec_args(expected_path: Any) -> dict[str, Any]:
    return {"command": "echo hi > out.txt", "expected_path": expected_path}


def test_exec_declared_expected_path_hit_verified(workspace: Path) -> None:
    target = workspace / "out.txt"
    target.write_text("hello", encoding="utf-8")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0, "stdout": "hi"},
            _exec_args(str(target)),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "verified"
    evidence = result.evidence
    assert evidence is not None
    assert evidence["path"] == str(target)
    assert evidence["size"] == 5
    assert evidence["format"] == "txt"
    assert evidence["exit_code"] == 0
    assert len(evidence["hash"]) == 16
    assert "stdout" not in evidence
    assert "probe_at" in evidence


def test_exec_sandbox_workspace_path_is_translated(workspace: Path) -> None:
    target = workspace / "out.txt"
    target.write_text("hello", encoding="utf-8")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            _exec_args("/workspace/out.txt"),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "verified"
    assert result.evidence is not None
    assert result.evidence["path"] == str(target)


def test_exec_expected_path_missing_failed(workspace: Path) -> None:
    missing = workspace / "absent.txt"
    result = run(
        verify_tool_result_async(
            "code_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            _exec_args(str(missing)),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "failed"
    assert "不存在" in result.reason
    assert result.blocks_completion is True


def test_exec_expected_path_empty_file_failed(workspace: Path) -> None:
    empty = workspace / "empty.txt"
    empty.write_bytes(b"")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            _exec_args(str(empty)),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "failed"
    assert "0 字节" in result.reason


def test_exec_read_only_output_unchanged_is_skipped() -> None:
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0, "output_changed": False},
            {"command": "ls"},
            workspace_path="C:/some/workspace",
        )
    )
    assert result is not None and result.status == "skipped"
    assert result.blocks_completion is False


def test_exec_changed_output_without_expected_path_is_unverified() -> None:
    result = run(
        verify_tool_result_async(
            "code_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0, "output_changed": True},
            {"source": "open('/output/x.txt','w').write('x')"},
            workspace_path="C:/some/workspace",
        )
    )
    assert result is not None and result.status == "unverified"
    assert result.blocks_completion is True


def test_exec_without_expected_path_stays_unverified() -> None:
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            {"command": "echo hi"},
            workspace_path="C:/some/workspace",
        )
    )
    assert result is not None and result.status == "unverified"
    assert result.evidence == {"exit_code": 0}


def test_exec_expected_path_outside_workspace_failed(
    workspace: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("hi", encoding="utf-8")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            _exec_args(str(outside)),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "failed"
    assert "不在工作区内" in result.reason


def test_exec_expected_path_traversal_failed(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("hi", encoding="utf-8")
    traversal = str(workspace / ".." / "outside.txt")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            _exec_args(traversal),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "failed"
    assert "不在工作区内" in result.reason


def test_exec_verification_does_not_execute_commands(
    monkeypatch: pytest.MonkeyPatch, workspace: Path
) -> None:
    target = workspace / "out.txt"
    target.write_text("hello", encoding="utf-8")

    def boom() -> Any:
        raise AssertionError("验证不得执行命令/启动沙箱")

    monkeypatch.setattr("sandbox.runner.get_sandbox_executor", boom)
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "沙箱执行完成",
            {"exit_code": 0},
            _exec_args(str(target)),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "verified"


def test_exec_tool_failure_failed_even_with_expected_path(workspace: Path) -> None:
    target = workspace / "out.txt"
    target.write_text("hello", encoding="utf-8")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            False,
            "沙箱执行失败（退出码 1）",
            {"exit_code": 1},
            _exec_args(str(target)),
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "failed"
    assert "工具自报失败" in result.reason


def test_exec_expected_path_from_data_is_supported(workspace: Path) -> None:
    target = workspace / "out.txt"
    target.write_text("hello", encoding="utf-8")
    result = run(
        verify_tool_result_async(
            "shell_exec",
            True,
            "ok",
            {"exit_code": 0, "expected_path": str(target)},
            {"command": "echo hi"},
            workspace_path=str(workspace),
        )
    )
    assert result is not None and result.status == "verified"


def test_exec_without_declaration_still_reported_missing() -> None:
    assert "code_exec" in missing_policies()
    assert "shell_exec" in missing_policies()
    assert "office_docx_write" in POLICIES
    assert "office_xlsx_write" in POLICIES