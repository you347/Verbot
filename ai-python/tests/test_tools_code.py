"""精确编辑 / 补丁 / 内容检索 / 符号检索的执行层测试。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core.config import settings  # noqa: E402
from app.core.verify_policies import verify_tool_result_async  # noqa: E402
from app.safety.sandbox_guard import PathNotAllowedError  # noqa: E402
from app.tools.code_tools import apply_patch, code_search, file_edit, grep  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    out = tmp_path / "output"
    monkeypatch.setattr(settings, "sandbox_output_dir", str(out))
    return root


class TestFileEdit:
    def test_unique_replace(self, workspace: Path) -> None:
        target = workspace / "app.py"
        target.write_text("def foo():\n    return 1\n", encoding="utf-8")
        result = run(file_edit(str(target), "return 1", "return 2", workspace_path=str(workspace)))
        assert result.ok is True
        assert "return 2" in target.read_text(encoding="utf-8")
        assert result.data["replacements"] == 1

    def test_ambiguous_refused(self, workspace: Path) -> None:
        target = workspace / "a.txt"
        target.write_text("x\nx\n", encoding="utf-8")
        result = run(file_edit(str(target), "x", "y", workspace_path=str(workspace)))
        assert result.ok is False
        assert target.read_text(encoding="utf-8") == "x\nx\n"

    def test_replace_all_and_expected_count(self, workspace: Path) -> None:
        target = workspace / "a.txt"
        target.write_text("x\nx\n", encoding="utf-8")
        result = run(
            file_edit(
                str(target), "x", "y", replace_all=True, expected_replacements=2,
                workspace_path=str(workspace),
            )
        )
        assert result.ok is True
        assert target.read_text(encoding="utf-8") == "y\ny\n"

    def test_crlf_preserved(self, workspace: Path) -> None:
        target = workspace / "win.txt"
        target.write_bytes(b"one\r\ntwo\r\n")
        result = run(file_edit(str(target), "one\ntwo", "ONE\nTWO", workspace_path=str(workspace)))
        assert result.ok is True
        assert target.read_bytes() == b"ONE\r\nTWO\r\n"

    def test_outside_workspace_rejected(self, tmp_path: Path, workspace: Path) -> None:
        target = tmp_path / "outside.txt"
        target.write_text("x", encoding="utf-8")
        with pytest.raises(PathNotAllowedError):
            run(file_edit(str(target), "x", "y", workspace_path=str(workspace)))


class TestApplyPatch:
    def test_multiple_hunks(self, workspace: Path) -> None:
        target = workspace / "f.txt"
        target.write_text("a\nb\nc\nd\ne\n", encoding="utf-8")
        patch = "@@ -1,2 +1,2 @@\n a\n-b\n+B\n@@ -4,2 +4,2 @@\n d\n-e\n+E\n"
        result = run(apply_patch(str(target), patch, workspace_path=str(workspace)))
        assert result.ok is True
        assert target.read_text(encoding="utf-8") == "a\nB\nc\nd\nE\n"
        assert result.data["hunks"] == 2

    def test_context_mismatch_is_atomic(self, workspace: Path) -> None:
        target = workspace / "f.txt"
        original = "a\nb\n"
        target.write_text(original, encoding="utf-8")
        patch = "@@ -1,1 +1,1 @@\n-nope\n+x\n"
        result = run(apply_patch(str(target), patch, workspace_path=str(workspace)))
        assert result.ok is False
        assert target.read_text(encoding="utf-8") == original

    def test_verification_hash_matches(self, workspace: Path) -> None:
        target = workspace / "f.txt"
        target.write_text("a\n", encoding="utf-8")
        patch = "@@ -1,1 +1,1 @@\n-a\n+b\n"
        result = run(apply_patch(str(target), patch, workspace_path=str(workspace)))
        assert result.ok is True
        verification = asyncio.run(
            verify_tool_result_async(
                "apply_patch", True, result.message, result.data, {},
                workspace_path=str(workspace),
            )
        )
        assert verification is not None
        assert verification.status == "verified"


class TestSandboxPathMapping:
    def test_edit_workspace_prefix(self, workspace: Path) -> None:
        target = workspace / "mapped.py"
        target.write_text("x = 1\n", encoding="utf-8")
        result = run(file_edit("/workspace/mapped.py", "x = 1", "x = 2", workspace_path=str(workspace)))
        assert result.ok is True
        assert target.read_text(encoding="utf-8") == "x = 2\n"

    def test_grep_workspace_prefix(self, workspace: Path) -> None:
        (workspace / "mapped.py").write_text("needle\n", encoding="utf-8")
        result = run(grep("/workspace", "needle", workspace_path=str(workspace)))
        assert result.ok is True
        assert result.data["matches"]


class TestGrep:
    def test_finds_content_and_skips_secrets(self, workspace: Path) -> None:
        (workspace / "a.py").write_text("def target():\n    pass\n", encoding="utf-8")
        (workspace / ".env").write_text("API_KEY=target\n", encoding="utf-8")
        result = run(grep(str(workspace), "target", workspace_path=str(workspace)))
        assert result.ok is True
        paths = {item["relative_path"] for item in result.data["matches"]}
        assert "a.py" in paths
        assert ".env" not in paths

    def test_glob_and_regex(self, workspace: Path) -> None:
        (workspace / "a.py").write_text("alpha = 1\n", encoding="utf-8")
        (workspace / "b.md").write_text("alpha = 2\n", encoding="utf-8")
        result = run(
            grep(str(workspace), r"alpha\s*=\s*\d", glob="*.py", workspace_path=str(workspace))
        )
        assert [item["relative_path"] for item in result.data["matches"]] == ["a.py"]

    def test_invalid_regex_is_param_error(self, workspace: Path) -> None:
        from app.schemas.common import ApiError

        with pytest.raises(ApiError):
            run(grep(str(workspace), "(", workspace_path=str(workspace)))


class TestCodeSearch:
    def test_marks_definition_and_references(self, workspace: Path) -> None:
        source = "def target():\n    return 1\n\ntarget()\n"
        (workspace / "m.py").write_text(source, encoding="utf-8")
        result = run(
            code_search("target", str(workspace), language="python", workspace_path=str(workspace))
        )
        assert result.ok is True
        assert result.data["definitions"]
        assert result.data["references"]
        assert result.data["definitions"][0]["line"] == 1

    def test_language_glob_filters(self, workspace: Path) -> None:
        (workspace / "m.py").write_text("target\n", encoding="utf-8")
        (workspace / "m.txt").write_text("target\n", encoding="utf-8")
        result = run(
            code_search("target", str(workspace), language="python", workspace_path=str(workspace))
        )
        assert {item["relative_path"] for item in result.data["references"]} == {"m.py"}