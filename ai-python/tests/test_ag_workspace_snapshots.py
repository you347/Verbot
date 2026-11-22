"""AG-4 工作区快照 / checkpoint / revert / 安全边界单测。

覆盖卡面 V-1/V-3/V-4/V-5：
- before/after hash、新增/修改/删除恢复、内容寻址去重；
- 冲突默认零写入 + force 覆盖 + 重复回滚幂等；
- 工作区外/``..``/symlink/敏感文件/大小/数量/总字节上限；
- manifest 原子写失败不损坏旧 checkpoint；blob/manifest 篡改被拒；
- partial checkpoint、task/checkpoint id 校验、跨工作区拒绝。

全部使用 ``tmp_path`` 真实文件；无网络、无 LLM。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.workspace import manifest as manifest_module  # noqa: E402
from app.workspace import storage as storage_module  # noqa: E402
from app.workspace import (  # noqa: E402
    BlobIntegrityError,
    CheckpointNotFoundError,
    IncompleteCaptureError,
    InvalidTaskIdError,
    ManifestError,
    NotARegularFileError,
    PathOutsideWorkspaceError,
    SensitiveFileError,
    SessionStateError,
    SnapshotLimitError,
    SnapshotManager,
    StorePathError,
    SymlinkNotAllowedError,
)


def _write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _blob_files(manager: SnapshotManager) -> list[Path]:
    root = manager.snapshot_root / "blobs"
    if not root.exists():
        return []
    return sorted(path for path in root.rglob("*") if path.is_file())


def _try_symlink(link: Path, target: Path, *, target_is_dir: bool = False) -> bool:
    try:
        os.symlink(target, link, target_is_directory=target_is_dir)
        return True
    except (OSError, NotImplementedError):
        if os.name == "nt" and target_is_dir:
            completed = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
            )
            return completed.returncode == 0
        return False


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    return root


@pytest.fixture()
def manager(workspace: Path) -> SnapshotManager:
    return SnapshotManager(workspace)


def _checkpoint_modified(manager: SnapshotManager, workspace: Path) -> str:
    target = workspace / "notes" / "a.txt"
    _write(target, "v1")
    session = manager.begin_checkpoint("task-1", "turn-9")
    session.capture_before(target)
    _write(target, "v2")
    session.capture_after("notes/a.txt")
    return session.finish_checkpoint()


# ---------------------------------------------------------------------------
# V-1 快照与恢复
# ---------------------------------------------------------------------------


def test_snapshot_hashes_change_type_and_revert_modified(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "notes" / "a.txt"
    _write(target, "v1")
    session = manager.begin_checkpoint("task-1", "turn-9")
    assert session.capture_before(target) == "notes/a.txt"
    _write(target, "v2")
    session.capture_after("notes/a.txt")
    checkpoint_id = session.finish_checkpoint()

    checkpoint = manager.get_checkpoint(checkpoint_id)
    assert checkpoint.task_id == "task-1"
    assert checkpoint.turn_id == "turn-9"
    assert checkpoint.status == "completed"
    assert len(checkpoint.files) == 1
    snapshot = checkpoint.files[0]
    assert snapshot.path == "notes/a.txt"
    assert snapshot.change_type == "modified"
    assert snapshot.existed_before and snapshot.existed_after
    assert snapshot.before_hash == _sha(b"v1")
    assert snapshot.after_hash == _sha(b"v2")
    assert snapshot.before_mode is not None and snapshot.after_mode is not None

    result = manager.revert_checkpoint(checkpoint_id)
    assert result.reverted is True
    assert result.restored == ("notes/a.txt",)
    assert result.deleted == ()
    assert target.read_text(encoding="utf-8") == "v1"

    updated = manager.get_checkpoint(checkpoint_id)
    assert updated.reverted_at is not None
    assert len(updated.reverts) == 1
    assert updated.reverts[0]["restored"] == ["notes/a.txt"]
    assert result.external_side_effects_not_reverted is True


def test_revert_restores_deleted_file_and_recreates_parents(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "deep" / "dir" / "x.txt"
    _write(target, "keep me")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("deep/dir/x.txt")
    target.unlink()
    target.parent.rmdir()
    target.parent.parent.rmdir()
    session.capture_after("deep/dir/x.txt")
    checkpoint_id = session.finish_checkpoint()

    result = manager.revert_checkpoint(checkpoint_id)
    assert result.reverted is True
    assert result.restored == ("deep/dir/x.txt",)
    assert target.read_text(encoding="utf-8") == "keep me"


def test_revert_deletes_added_file(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "new.txt"
    session = manager.begin_checkpoint("task-1")
    session.capture_before("new.txt")
    _write(target, "brand new")
    session.capture_after("new.txt")
    checkpoint_id = session.finish_checkpoint()

    result = manager.revert_checkpoint(checkpoint_id)
    assert result.reverted is True
    assert result.deleted == ("new.txt",)
    assert not target.exists()


def test_revert_added_file_already_removed_is_idempotent(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "new.txt"
    session = manager.begin_checkpoint("task-1")
    session.capture_before("new.txt")
    _write(target, "brand new")
    session.capture_after("new.txt")
    checkpoint_id = session.finish_checkpoint()

    target.unlink()
    result = manager.revert_checkpoint(checkpoint_id)
    assert result.reverted is True
    assert result.deleted == ()
    assert {"path": "new.txt", "reason": "already_reverted"} in result.skipped


def test_unchanged_rewrite_is_not_diffable_and_skipped_on_revert(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "same.txt"
    _write(target, "same")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("same.txt")
    _write(target, "same")
    session.capture_after("same.txt")
    checkpoint_id = session.finish_checkpoint()

    assert manager.get_checkpoint(checkpoint_id).files[0].change_type == "unchanged"
    diff = manager.diff_checkpoint(checkpoint_id)
    assert diff.files == ()
    assert diff.text == ""
    result = manager.revert_checkpoint(checkpoint_id)
    assert result.reverted is True
    assert result.skipped == ({"path": "same.txt", "reason": "unchanged"},)


# ---------------------------------------------------------------------------
# V-3 冲突 / force / 全有或全无
# ---------------------------------------------------------------------------


def test_conflict_writes_nothing_until_force(manager: SnapshotManager, workspace: Path) -> None:
    a = workspace / "a.txt"
    b = workspace / "b.txt"
    _write(a, "a1")
    _write(b, "b1")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    session.capture_before("b.txt")
    _write(a, "a2")
    _write(b, "b2")
    session.capture_after("a.txt")
    session.capture_after("b.txt")
    checkpoint_id = session.finish_checkpoint()

    _write(a, "user-edit")

    blocked = manager.revert_checkpoint(checkpoint_id)
    assert blocked.reverted is False
    assert blocked.forced is False
    assert [conflict.path for conflict in blocked.conflicts] == ["a.txt"]
    assert blocked.conflicts[0].reason == "content_changed"
    # 全有或全无：冲突时 b 也不能被回滚。
    assert a.read_text(encoding="utf-8") == "user-edit"
    assert b.read_text(encoding="utf-8") == "b2"

    forced = manager.revert_checkpoint(checkpoint_id, force=True)
    assert forced.reverted is True
    assert forced.forced is True
    assert [conflict.path for conflict in forced.conflicts] == ["a.txt"]
    assert sorted(forced.restored) == ["a.txt", "b.txt"]
    assert a.read_text(encoding="utf-8") == "a1"
    assert b.read_text(encoding="utf-8") == "b1"

    repeated = manager.revert_checkpoint(checkpoint_id)
    assert repeated.reverted is True
    assert repeated.restored == ()
    assert {item["reason"] for item in repeated.skipped} == {"already_reverted"}


def test_revert_refuses_directory_replacement_even_with_force(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "a.txt"
    _write(target, "v1")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    _write(target, "v2")
    session.capture_after("a.txt")
    checkpoint_id = session.finish_checkpoint()

    target.unlink()
    target.mkdir()
    with pytest.raises(NotARegularFileError):
        manager.revert_checkpoint(checkpoint_id, force=True)
    assert target.is_dir()


# ---------------------------------------------------------------------------
# V-4 安全边界
# ---------------------------------------------------------------------------


def test_outside_and_dotdot_paths_rejected(manager: SnapshotManager, workspace: Path) -> None:
    outside = workspace.parent / "outside.txt"
    _write(outside, "outside")
    with pytest.raises(PathOutsideWorkspaceError):
        manager.begin_checkpoint("task-1").capture_before(outside)
    with pytest.raises(PathOutsideWorkspaceError):
        manager.begin_checkpoint("task-1").capture_before("../outside.txt")
    with pytest.raises(PathOutsideWorkspaceError):
        manager.begin_checkpoint("task-1").capture_before("")


@pytest.mark.skipif(os.name != "nt", reason="Windows 专有路径语义")
def test_windows_ads_unc_and_drive_relative_rejected(manager: SnapshotManager) -> None:
    for bad in ("file.txt:evil", "C:relative.txt", r"\\server\share\x.txt", "//server/share/x.txt"):
        with pytest.raises(PathOutsideWorkspaceError):
            manager.begin_checkpoint("task-1").capture_before(bad)


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "sub/.env.production",
        "keys/server.pem",
        "certs/client.key",
        ".git/config",
        ".ssh/id_rsa",
        "node_modules/pkg/index.js",
    ],
)
def test_sensitive_paths_rejected(manager: SnapshotManager, path: str) -> None:
    with pytest.raises(SensitiveFileError):
        manager.begin_checkpoint("task-1").capture_before(path)
    assert _blob_files(manager) == []


def test_store_subtree_rejected(workspace: Path) -> None:
    manager = SnapshotManager(workspace, ".snap-store")
    with pytest.raises(StorePathError):
        manager.begin_checkpoint("task-1").capture_before(".snap-store/x.json")
    with pytest.raises(SensitiveFileError):
        manager.begin_checkpoint("task-1").capture_before(".verbot/snapshots/x.json")


def test_symlink_file_and_dir_rejected(manager: SnapshotManager, workspace: Path) -> None:
    outside_dir = workspace.parent / "outside-dir"
    outside_dir.mkdir()
    _write(outside_dir / "secret.txt", "outside")

    file_link_ok = _try_symlink(workspace / "link.txt", outside_dir / "secret.txt")
    if file_link_ok:
        with pytest.raises(SymlinkNotAllowedError):
            manager.begin_checkpoint("task-1").capture_before("link.txt")

    dir_link_ok = _try_symlink(workspace / "link-dir", outside_dir, target_is_dir=True)
    if dir_link_ok:
        with pytest.raises(SymlinkNotAllowedError):
            manager.begin_checkpoint("task-1").capture_before("link-dir/secret.txt")

    if not file_link_ok and not dir_link_ok:
        pytest.skip("当前环境无法创建符号链接/junction")


def test_single_file_size_limit_rejected_before_blob_write(workspace: Path) -> None:
    manager = SnapshotManager(workspace, max_file_bytes=4)
    _write(workspace / "big.txt", "12345")
    with pytest.raises(SnapshotLimitError):
        manager.begin_checkpoint("task-1").capture_before("big.txt")
    assert _blob_files(manager) == []


def test_checkpoint_file_count_limit(workspace: Path) -> None:
    manager = SnapshotManager(workspace, max_files_per_checkpoint=2)
    for name in ("a.txt", "b.txt", "c.txt"):
        _write(workspace / name, name)
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    session.capture_before("b.txt")
    with pytest.raises(SnapshotLimitError):
        session.capture_before("c.txt")


def test_checkpoint_total_bytes_limit(workspace: Path) -> None:
    manager = SnapshotManager(workspace, max_total_bytes_per_checkpoint=3)
    target = workspace / "a.txt"
    _write(target, "ab")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    _write(target, "abc")
    session.capture_after("a.txt")
    with pytest.raises(SnapshotLimitError):
        session.finish_checkpoint()
    assert not manifest_module.manifest_path(
        manager.snapshot_root, "task-1", session.checkpoint_id
    ).exists()
    assert manager.list_checkpoints() == []


def test_task_and_checkpoint_id_validation(manager: SnapshotManager) -> None:
    with pytest.raises(InvalidTaskIdError):
        manager.begin_checkpoint("../evil")
    with pytest.raises(InvalidTaskIdError):
        manager.begin_checkpoint("CON")
    with pytest.raises(CheckpointNotFoundError):
        manager.get_checkpoint("../../etc/passwd")
    with pytest.raises(CheckpointNotFoundError):
        manager.get_checkpoint("cp_short")
    with pytest.raises(CheckpointNotFoundError):
        manager.get_checkpoint("cp_missing_00000000")


# ---------------------------------------------------------------------------
# 原子性 / 篡改 / partial / 去重 / 跨工作区
# ---------------------------------------------------------------------------


def test_manifest_write_failure_keeps_previous_checkpoint(manager: SnapshotManager, workspace: Path, monkeypatch) -> None:
    checkpoint_id = _checkpoint_modified(manager, workspace)
    old_manifest = manifest_module.manifest_path(
        manager.snapshot_root, "task-1", checkpoint_id
    ).read_bytes()

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("app.workspace.manifest.atomic_write_bytes", boom)

    target = workspace / "notes" / "a.txt"
    session = manager.begin_checkpoint("task-1")
    session.capture_before("notes/a.txt")
    _write(target, "v3")
    session.capture_after("notes/a.txt")
    with pytest.raises(OSError):
        session.finish_checkpoint()

    assert (
        manifest_module.manifest_path(manager.snapshot_root, "task-1", checkpoint_id).read_bytes()
        == old_manifest
    )
    assert len(manager.get_checkpoint(checkpoint_id).files) == 1
    assert [item.checkpoint_id for item in manager.list_checkpoints()] == [checkpoint_id]
    assert not manifest_module.manifest_path(
        manager.snapshot_root, "task-1", session.checkpoint_id
    ).exists()


def test_atomic_write_helper_preserves_target_on_replace_failure(workspace: Path, monkeypatch) -> None:
    target = workspace / "data.bin"
    _write(target, b"old")

    def boom(*args, **kwargs):
        raise OSError("replace failed")

    monkeypatch.setattr(storage_module.os, "replace", boom)
    with pytest.raises(OSError):
        storage_module.atomic_write_bytes(target, b"new")

    assert target.read_bytes() == b"old"
    assert list(workspace.glob(".tmp-ag4-*")) == []


def test_revert_restore_failure_keeps_current_content(manager: SnapshotManager, workspace: Path, monkeypatch) -> None:
    checkpoint_id = _checkpoint_modified(manager, workspace)
    target = workspace / "notes" / "a.txt"

    def boom(*args, **kwargs):
        raise OSError("write failed")

    monkeypatch.setattr("app.workspace.snapshots.atomic_write_bytes", boom)
    with pytest.raises(OSError):
        manager.revert_checkpoint(checkpoint_id)

    assert target.read_text(encoding="utf-8") == "v2"
    assert manager.get_checkpoint(checkpoint_id).reverted_at is None


def test_blob_tampering_detected_before_any_write(manager: SnapshotManager, workspace: Path) -> None:
    a = workspace / "a.txt"
    b = workspace / "b.txt"
    _write(a, "a1")
    _write(b, "b1")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    session.capture_before("b.txt")
    _write(a, "a2")
    _write(b, "b2")
    session.capture_after("a.txt")
    session.capture_after("b.txt")
    checkpoint_id = session.finish_checkpoint()

    checkpoint = manager.get_checkpoint(checkpoint_id)
    snapshot_a = next(item for item in checkpoint.files if item.path == "a.txt")
    blob_path = manager.blobs.path_for(snapshot_a.before_hash)
    blob_path.write_bytes(b"tampered")

    with pytest.raises(BlobIntegrityError):
        manager.revert_checkpoint(checkpoint_id)
    # 先读齐所有 blob 再写文件：a 未被部分恢复。
    assert a.read_text(encoding="utf-8") == "a2"
    assert b.read_text(encoding="utf-8") == "b2"


def test_manifest_path_traversal_tamper_rejected(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint_modified(manager, workspace)
    path = manifest_module.manifest_path(manager.snapshot_root, "task-1", checkpoint_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["files"][0]["path"] = "../escape.txt"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ManifestError):
        manager.get_checkpoint(checkpoint_id)


def test_manifest_sensitive_path_tamper_rejected(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint_modified(manager, workspace)
    path = manifest_module.manifest_path(manager.snapshot_root, "task-1", checkpoint_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["files"][0]["path"] = ".env"
    path.write_text(json.dumps(payload), encoding="utf-8")

    checkpoint = manager.get_checkpoint(checkpoint_id)
    assert checkpoint.files[0].path == ".env"
    with pytest.raises(SensitiveFileError):
        manager.diff_checkpoint(checkpoint_id)
    with pytest.raises(SensitiveFileError):
        manager.revert_checkpoint(checkpoint_id)
    assert not (workspace / ".env").exists()


def test_partial_checkpoint_and_session_state(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "a.txt"
    _write(target, "v1")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    with pytest.raises(IncompleteCaptureError):
        session.finish_checkpoint()

    checkpoint_id = session.finish_checkpoint(status="partial")
    checkpoint = manager.get_checkpoint(checkpoint_id)
    assert checkpoint.status == "partial"
    assert checkpoint.files == ()

    with pytest.raises(SessionStateError):
        session.capture_before("a.txt")
    with pytest.raises(SessionStateError):
        session.finish_checkpoint()


def test_capture_after_requires_before(manager: SnapshotManager, workspace: Path) -> None:
    _write(workspace / "a.txt", "v1")
    session = manager.begin_checkpoint("task-1")
    with pytest.raises(SessionStateError):
        session.capture_after("a.txt")


def test_blob_content_addressing_dedupes(manager: SnapshotManager, workspace: Path) -> None:
    target = workspace / "a.txt"
    _write(target, "A")
    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    _write(target, "B")
    session.capture_after("a.txt")
    first = session.finish_checkpoint()

    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    _write(target, "A")
    session.capture_after("a.txt")
    second = session.finish_checkpoint()
    assert first != second

    blobs = _blob_files(manager)
    assert {path.name for path in blobs} == {_sha(b"A"), _sha(b"B")}
    assert len(blobs) == 2

    session = manager.begin_checkpoint("task-1")
    session.capture_before("a.txt")
    _write(target, "B")
    session.capture_after("a.txt")
    session.finish_checkpoint()
    assert len(_blob_files(manager)) == 2


def test_list_checkpoints_filter_and_workspace_mismatch(manager: SnapshotManager, workspace: Path, tmp_path: Path) -> None:
    first = _checkpoint_modified(manager, workspace)
    second = _checkpoint_modified(manager, workspace)
    all_items = manager.list_checkpoints()
    assert {item.checkpoint_id for item in all_items} == {first, second}
    assert [item.created_at for item in all_items] == sorted(
        [item.created_at for item in all_items], reverse=True
    )
    assert manager.list_checkpoints(task_id="task-1")
    assert manager.list_checkpoints(task_id="task-2") == []

    other_workspace = tmp_path / "other-ws"
    other_workspace.mkdir()
    other_manager = SnapshotManager(other_workspace, manager.snapshot_root)
    with pytest.raises(ManifestError):
        other_manager.get_checkpoint(first)
    assert other_manager.list_checkpoints() == []


def test_revert_symlink_swap_rejected(manager: SnapshotManager, workspace: Path) -> None:
    checkpoint_id = _checkpoint_modified(manager, workspace)
    target = workspace / "notes" / "a.txt"
    outside = workspace.parent / "outside.txt"
    _write(outside, "outside")

    target.unlink()
    if not _try_symlink(target, outside):
        pytest.skip("当前环境无法创建符号链接")

    with pytest.raises(SymlinkNotAllowedError):
        manager.revert_checkpoint(checkpoint_id, force=True)
    assert outside.read_text(encoding="utf-8") == "outside"
    assert target.is_symlink()