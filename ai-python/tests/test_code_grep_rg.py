"""grep 的 ripgrep 后端黄金差分（rg 缺失时整文件 skip）。

口径：同一工作区分别用 ``VERBOT_GREP_BACKEND=python|rg`` 调用真实 ``grep``，
断言命中列表（含顺序）、截断标志与 glob/大小写/非 ASCII 列号完全一致；
regex 与 context_lines 不在 rg 后端范围内，走 Python 回退也必须一致。
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest

from app.tools import code_tools
from app.tools.code_tools import grep

pytestmark = pytest.mark.skipif(shutil.which("rg") is None, reason="ripgrep 未安装")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "a.py").write_text("needle one\nx needle two\n", encoding="utf-8")
    (root / "c.txt").write_text("needle text\n", encoding="utf-8")
    (root / ".hidden.py").write_text("needle hidden\n", encoding="utf-8")
    (root / "unicode.py").write_text("# 中文注释 needle 结尾\n", encoding="utf-8")
    sub = root / "b"
    sub.mkdir()
    (sub / "a.py").write_text("needle in b/a\n", encoding="utf-8")
    (sub / "z.py").write_text("needle in b/z\n", encoding="utf-8")
    # 必须排除：密钥文件 + 生成目录
    (root / ".env").write_text("needle secret\n", encoding="utf-8")
    (root / "secret.key").write_text("needle secret\n", encoding="utf-8")
    skipped = root / "node_modules"
    skipped.mkdir()
    (skipped / "x.js").write_text("needle skip\n", encoding="utf-8")
    return root


def _search(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
    *,
    pattern: str = "needle",
    **kwargs: Any,
):
    monkeypatch.setenv("VERBOT_GREP_BACKEND", backend)
    return run(grep(str(root), pattern, workspace_path=str(root), **kwargs))


def test_rg_matches_python_exactly(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _search(workspace, monkeypatch, "python")
    actual = _search(workspace, monkeypatch, "rg")

    assert actual.data["matches"] == expected.data["matches"]
    assert actual.truncated is expected.truncated is False
    paths = [item["relative_path"] for item in actual.data["matches"]]
    assert "node_modules/x.js" not in paths
    assert ".env" not in paths and "secret.key" not in paths
    assert ".hidden.py" in paths, "os.walk 会包含隐藏文件，rg 用 --hidden 对齐"
    assert "unicode.py" in paths, "非 ASCII 行的列号必须按字符换算"
    assert (actual.data or {}).get("scanned_files", 0) > 0


def test_rg_glob_and_case_parity(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _search(workspace, monkeypatch, "python", glob="*.py")
    actual = _search(workspace, monkeypatch, "rg", glob="*.py")
    assert actual.data["matches"] == expected.data["matches"]
    assert all(item["relative_path"].endswith(".py") for item in actual.data["matches"])

    expected_ci = _search(
        workspace, monkeypatch, "python", pattern="NEEDLE", case_sensitive=False
    )
    actual_ci = _search(
        workspace, monkeypatch, "rg", pattern="NEEDLE", case_sensitive=False
    )
    assert actual_ci.data["matches"] == expected_ci.data["matches"]


def test_rg_truncation_matches_python(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (workspace / "many.py").write_text("\n".join(["needle"] * 50), encoding="utf-8")
    expected = _search(workspace, monkeypatch, "python", max_results=10)
    actual = _search(workspace, monkeypatch, "rg", max_results=10)
    assert expected.truncated is True
    assert actual.truncated is True
    assert actual.data["matches"] == expected.data["matches"]


def test_regex_and_context_fall_back(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _search(
        workspace, monkeypatch, "python", pattern=r"needle\s+\w+", regex=True
    )
    actual = _search(
        workspace, monkeypatch, "rg", pattern=r"needle\s+\w+", regex=True
    )
    assert actual.data["matches"] == expected.data["matches"]

    expected_ctx = _search(workspace, monkeypatch, "python", context_lines=1)
    actual_ctx = _search(workspace, monkeypatch, "rg", context_lines=1)
    assert actual_ctx.data["matches"] == expected_ctx.data["matches"]


def test_missing_rg_falls_back_to_python(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = _search(workspace, monkeypatch, "python")
    monkeypatch.setattr(code_tools, "_rg_binary", lambda: None)
    actual = _search(workspace, monkeypatch, "rg")
    assert actual.data["matches"] == expected.data["matches"]
