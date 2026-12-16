"""本文件用途：file_write 写后回读策略（app/core/verify_policies.py）单测 + 接线门禁。

覆盖：
- 回读一致（mode=w 内容/大小）→ verified；
- 文件不存在 / 大小不符 / 内容不符 → failed；
- mode=a 只校验存在与大小（不猜追加前内容）→ verified；
- 工具自报失败 → failed 且不读文件；
- 未注册工具 → None（不改变行为）；缺回读路径 → unverified；
- orchestrator 已调用 verify_tool_result 并在 blocks_completion 时降级（源码门禁）。
"""

from __future__ import annotations

from pathlib import Path

from app.core.verify_policies import FILE_WRITE_SPEC, POLICIES, verify_tool_result

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]


def _args(content: str, mode: str = "w") -> dict[str, str]:
    return {"path": "unused-in-probe", "content": content, "mode": mode}


def test_file_write_read_back_verified(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hello")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功，5 字节",
        data={"path": str(target), "size": 5},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "verified"
    assert result.evidence is not None
    assert result.evidence["actual_size"] == 5
    assert "sha256_prefix" in result.evidence


def test_file_write_missing_file_fails(tmp_path: Path) -> None:
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(tmp_path / "absent.txt"), "size": 5},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "文件不存在" in result.reason


def test_file_write_size_mismatch_fails(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hello")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 99},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "大小不一致" in result.reason


def test_file_write_content_mismatch_same_size_fails(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"hellx")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 5},
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "内容" in result.reason


def test_file_write_append_checks_size_only(tmp_path: Path) -> None:
    target = tmp_path / "out.txt"
    target.write_bytes(b"oldnew")
    result = verify_tool_result(
        "file_write",
        ok=True,
        message="写入成功",
        data={"path": str(target), "size": 6},
        call_args=_args("new", mode="a"),
    )
    assert result is not None
    assert result.status == "verified"
    assert result.evidence is not None
    assert result.evidence["append_checked"] == "size_only"


def test_file_write_tool_failure_is_failed_without_probe(tmp_path: Path) -> None:
    result = verify_tool_result(
        "file_write",
        ok=False,
        message="磁盘已满",
        data=None,
        call_args=_args("hello"),
    )
    assert result is not None
    assert result.status == "failed"
    assert "工具自报失败" in result.reason


def test_file_write_tool_failure_carries_path_evidence(tmp_path: Path) -> None:
    """工具自报失败要带目标路径证据：供完成闸按同路径后续成功写判定已修复。"""
    target = str(tmp_path / "x.txt")
    result = verify_tool_result(
        "file_write",
        ok=False,
        message="写入被拒",
        data=None,
        call_args={"path": target, "content": "hi"},
    )
    assert result is not None
    assert result.status == "failed"
    assert result.evidence is not None
    assert result.evidence["path"] == target


def test_unknown_tool_is_not_modified() -> None:
    assert "file_read" not in POLICIES
    result = verify_tool_result(
        "file_read", ok=True, message="ok", data={"path": "x"}, call_args={}
    )
    assert result is None


def test_missing_read_back_path_is_unverified() -> None:
    result = verify_tool_result(
        "file_write", ok=True, message="ok", data={"size": 5}, call_args=_args("hello")
    )
    assert result is not None
    assert result.status == "unverified"
    assert result.blocks_completion is True


def test_policy_spec_is_write_mode() -> None:
    assert FILE_WRITE_SPEC.mode == "write"
    assert FILE_WRITE_SPEC.probe_label == "file_read_back"


def test_orchestrator_wires_verification_before_step_commit() -> None:
    """源码门禁：工具结果后必须调用异步校验，且 blocks_completion 时把结果降级为失败。"""
    # 编排器已按 graph/工具循环/恢复/监督拆包；校验调用位于 orch_loop，
    # orchestrator.py 作为 facade 仍负责导出 verify_policies 接口供 _o() 访问。
    facade = (AI_PYTHON_DIR / "app/core/orchestrator.py").read_text(encoding="utf-8")
    source = (AI_PYTHON_DIR / "app/core/orch_loop.py").read_text(encoding="utf-8")
    assert "from app.core.verify_policies import" in facade
    assert "verify_tool_result_async" in facade
    assert "verification_for_blocked_tool" in facade
    assert "verification_for_blocked_tool" in source
    assert "await _o().verify_tool_result_async(" in source
    assert "blocks_completion" in source
    assert "写后校验未通过" in source
    # 降级使用 Pydantic model_copy，且发生在 outputs 回调 / step 上报之前
    assert "result.model_copy(" in source
    verify_at = source.index("await _o().verify_tool_result_async(")
    assert "_report_output(" in source[verify_at:]
    assert "status=\"done\" if result.ok else \"error\"" in source

# ---------------------------------------------------------------------------
# 全工具覆盖 / 默认不完成 / async 探针（fake 外部服务，不读 token、不连真实服务）
# ---------------------------------------------------------------------------

import asyncio

from app.core.verify_policies import missing_policies, verify_tool_result_async
from app.tools.base import ToolResult


def _run(coro):
    return asyncio.run(coro)


def test_blocked_tool_verification_blocks_write_but_not_read() -> None:
    from app.core.verify_policies import verification_for_blocked_tool

    for tool in ("file_write", "kwey_write", "code_exec", "shell_exec"):
        blocked = verification_for_blocked_tool(tool, "用户拒绝执行（操作许可）")
        assert blocked is not None
        # P1-4：拒绝/超时 = blocked（确定未执行），不是 failed；不阻断任务完成
        assert blocked.status == "blocked"
        assert blocked.blocks_completion is False
        assert "拒绝" in blocked.reason

    assert verification_for_blocked_tool("file_read", "用户拒绝执行") is None
    assert verification_for_blocked_tool("web_search", "用户拒绝执行") is None


def test_exec_tools_are_unverified_by_default() -> None:
    missing = missing_policies()
    assert "code_exec" in missing and "shell_exec" in missing
    for tool in ("code_exec", "shell_exec"):
        result = _run(verify_tool_result_async(tool, True, "ok", {"stdout": "hi"}, {}))
        assert result is not None
        assert result.status == "unverified"
        assert result.blocks_completion is True


def test_read_only_tools_are_not_checked() -> None:
    for tool in ("file_read", "web_search", "kwey_read", "daymind_query_schedule"):
        assert _run(verify_tool_result_async(tool, True, "ok", {}, {})) is None


def test_kwey_write_reads_back_content(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    async def fake_call(tool_code, arguments, *, agent_id=None):
        calls.append((tool_code, arguments))
        return ToolResult(tool=tool_code, ok=True, data={"content": "hello"}, message="ok", elapsed_ms=1)

    monkeypatch.setattr("app.tools.kwey_tools._call_kwey", fake_call)
    result = _run(
        verify_tool_result_async(
            "kwey_write", True, "ok", {"path": "notes/a.md"}, {"path": "notes/a.md", "content": "hello"}
        )
    )
    assert result is not None and result.status == "verified"
    assert calls and calls[0][0] == "kwey_read"


def test_kwey_create_tolerates_trimmed_trailing_newline(monkeypatch) -> None:
    """Kwey 落盘会裁剪结尾换行；正文一致时不应因末尾 \\n 差异判校验失败。"""

    async def fake_call(tool_code, arguments, *, agent_id=None):
        return ToolResult(tool=tool_code, ok=True, data={"content": "hello body"}, message="ok", elapsed_ms=1)

    monkeypatch.setattr("app.tools.kwey_tools._call_kwey", fake_call)
    result = _run(
        verify_tool_result_async(
            "kwey_create",
            True,
            "ok",
            {"path": "notes/a.md"},
            {"path": "notes/a.md", "content": "hello body\n"},
        )
    )
    assert result is not None and result.status == "verified"


def test_kwey_append_reads_back_text(monkeypatch) -> None:
    async def fake_call(tool_code, arguments, *, agent_id=None):
        return ToolResult(tool=tool_code, ok=True, data={"content": "old\nnew"}, message="ok", elapsed_ms=1)

    monkeypatch.setattr("app.tools.kwey_tools._call_kwey", fake_call)
    ok_result = _run(
        verify_tool_result_async(
            "kwey_append", True, "ok", {"path": "notes/a.md"}, {"path": "notes/a.md", "text": "new"}
        )
    )
    assert ok_result is not None and ok_result.status == "verified"

    async def fake_missing(tool_code, arguments, *, agent_id=None):
        return ToolResult(tool=tool_code, ok=True, data={"content": "old"}, message="ok", elapsed_ms=1)

    monkeypatch.setattr("app.tools.kwey_tools._call_kwey", fake_missing)
    bad = _run(
        verify_tool_result_async(
            "kwey_append", True, "ok", {"path": "notes/a.md"}, {"path": "notes/a.md", "text": "new"}
        )
    )
    assert bad is not None and bad.status == "failed"


def test_daymind_create_task_reads_back(monkeypatch) -> None:
    async def fake_request(method, path, payload=None):
        assert method == "GET"
        return [{"id": "t1", "title": "x"}]

    monkeypatch.setattr("app.tools.daymind_tools._request", fake_request)
    result = _run(
        verify_tool_result_async(
            "daymind_create_task",
            True,
            "ok",
            {"created_count": 1, "tasks": [{"id": "t1"}]},
            {},
        )
    )
    assert result is not None and result.status == "verified"


def test_daymind_delete_task_reads_back_absence(monkeypatch) -> None:
    async def fake_present(method, path, payload=None):
        return [{"id": "t1"}]

    monkeypatch.setattr("app.tools.daymind_tools._request", fake_present)
    bad = _run(
        verify_tool_result_async("daymind_delete_task", True, "ok", {"id": "t1"}, {"task_id": "t1"})
    )
    assert bad is not None and bad.status == "failed"

    async def fake_absent(method, path, payload=None):
        return []

    monkeypatch.setattr("app.tools.daymind_tools._request", fake_absent)
    ok_result = _run(
        verify_tool_result_async("daymind_delete_task", True, "ok", {"id": "t1"}, {"task_id": "t1"})
    )
    assert ok_result is not None and ok_result.status == "verified"


def test_daymind_habit_check_reads_back(monkeypatch) -> None:
    async def fake_request(method, path, payload=None):
        return [{"id": "h1", "name": "喝水", "checks": ["2026-11-22"]}]

    monkeypatch.setattr("app.tools.daymind_tools._request", fake_request)
    result = _run(
        verify_tool_result_async(
            "daymind_check_habit",
            True,
            "ok",
            {"habit": "喝水", "date": "2026-11-22", "checked": True},
            {},
        )
    )
    assert result is not None and result.status == "verified"
