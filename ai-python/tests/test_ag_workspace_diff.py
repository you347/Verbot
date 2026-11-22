"""AG-4 checkpoint diff 单测（卡面 V-2）。

覆盖：文本修改/新增/删除、二进制摘要、截断、context_lines、只读无副作用。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.workspace import SnapshotManager  # noqa: E402


def _write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    return root


@pytest.fixture()
def manager(workspace: Path) -> SnapshotManager:
    return SnapshotManager(workspace)


def _checkpoint(
    manager: SnapshotManager,
    workspace: Path,
    path: str,
    *,
    before: str | bytes | None,
    after: str | bytes | None,
) -> str:
    target = workspace / path
    if before is not None:
        _write(target, before)
    session = manager.begin_checkpoint("task-1", "turn-1")
    session.capture_before(path)
    if after is None:
        target.unlink()
    else:
        _write(target, after)
    session.capture_after(path)
    return session.finish_checkpoint()


def test_modified_text_diff_has_headers_hunks_and_stats(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint(
        manager,
        workspace,
        "a.txt",
        before="one\ntwo\nthree\n",
        after="one\nTWO\nthree\nfour\n",
    )
    result = manager.diff_checkpoint(checkpoint_id)
    assert result.truncated is False
    assert len(result.files) == 1
    file_diff = result.files[0]
    assert file_diff.path == "a.txt"
    assert file_diff.change_type == "modified"
    assert file_diff.binary is False
    assert file_diff.additions == 2
    assert file_diff.deletions == 1
    assert "--- a/a.txt" in result.text
    assert "+++ b/a.txt" in result.text
    assert "@@" in result.text
    assert "-two" in result.text
    assert "+TWO" in result.text
    assert "+four" in result.text


def test_added_file_uses_dev_null(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint(manager, workspace, "new.txt", before=None, after="brand new\n")
    result = manager.diff_checkpoint(checkpoint_id)
    file_diff = result.files[0]
    assert file_diff.change_type == "added"
    assert file_diff.additions == 1
    assert file_diff.deletions == 0
    assert result.text.startswith("--- /dev/null\n+++ b/new.txt\n")
    assert "+brand new" in result.text


def test_deleted_file_uses_dev_null(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint(manager, workspace, "old.txt", before="old line\n", after=None)
    result = manager.diff_checkpoint(checkpoint_id)
    file_diff = result.files[0]
    assert file_diff.change_type == "deleted"
    assert file_diff.additions == 0
    assert file_diff.deletions == 1
    assert result.text.startswith("--- a/old.txt\n+++ /dev/null\n")
    assert "-old line" in result.text


def test_binary_diff_is_summary_only(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint(
        manager,
        workspace,
        "blob.bin",
        before=b"\x00before\x01",
        after=b"\x00after\x02",
    )
    result = manager.diff_checkpoint(checkpoint_id)
    file_diff = result.files[0]
    assert file_diff.binary is True
    assert file_diff.change_type == "modified"
    assert file_diff.additions == 0 and file_diff.deletions == 0
    assert "Binary files a/blob.bin and b/blob.bin differ" in file_diff.text
    assert not any(
        line.startswith(("+", "-")) for line in result.text.splitlines()
    ), "二进制 diff 不应输出 +/- 内容行"


def test_gb18030_text_is_treated_as_text(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint(
        manager,
        workspace,
        "中文.txt",
        before="中文\n".encode("gb18030"),
        after="中文化\n".encode("gb18030"),
    )
    result = manager.diff_checkpoint(checkpoint_id)
    file_diff = result.files[0]
    assert file_diff.binary is False
    assert "a/中文.txt" in result.text
    assert "+中文化" in result.text


def test_diff_truncates_at_max_chars(manager: SnapshotManager, workspace: Path) -> None:
    before = "\n".join(f"old-{index:04d}" for index in range(500)) + "\n"
    after = "\n".join(f"new-{index:04d}" for index in range(500)) + "\n"
    checkpoint_id = _checkpoint(manager, workspace, "big.txt", before=before, after=after)

    result = manager.diff_checkpoint(checkpoint_id, max_chars=200)
    assert result.truncated is True
    assert "[diff truncated]" in result.text
    assert len(result.text) <= 200 + len("\n[diff truncated]\n")
    # 元数据不截断
    assert result.files[0].additions == 500
    assert result.files[0].deletions == 500


def test_context_lines_controls_hunk_context(manager: SnapshotManager, workspace: Path) -> None:
    before = "\n".join(f"line{index}" for index in range(10)) + "\n"
    after = before.replace("line4", "LINE4")
    checkpoint_id = _checkpoint(manager, workspace, "ctx.txt", before=before, after=after)

    default_diff = manager.diff_checkpoint(checkpoint_id)
    assert " line3" in default_diff.text
    assert " line5" in default_diff.text

    tight_diff = manager.diff_checkpoint(checkpoint_id, context_lines=0)
    assert " line3" not in tight_diff.text
    assert " line5" not in tight_diff.text
    assert "-line4" in tight_diff.text
    assert "+LINE4" in tight_diff.text


def test_diff_is_read_only(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint(manager, workspace, "a.txt", before="v1\n", after="v2\n")
    target = workspace / "a.txt"
    before_bytes = target.read_bytes()
    before_blobs = {
        path: path.read_bytes()
        for path in (manager.snapshot_root / "blobs").rglob("*")
        if path.is_file()
    }

    first = manager.diff_checkpoint(checkpoint_id)
    second = manager.diff_checkpoint(checkpoint_id)

    assert first.text == second.text
    assert target.read_bytes() == before_bytes
    after_blobs = {
        path: path.read_bytes()
        for path in (manager.snapshot_root / "blobs").rglob("*")
        if path.is_file()
    }
    assert after_blobs == before_blobs


def test_diff_unknown_checkpoint_rejected(manager: SnapshotManager) -> None:
    from app.workspace import CheckpointNotFoundError

    with pytest.raises(CheckpointNotFoundError):
        manager.diff_checkpoint("cp_missing_00000000")