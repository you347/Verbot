"""文件级 checkpoint / 快照 / 安全 revert（AG-4 核心）。

用法（G-A2 hook 规格的最小形态）::

    manager = SnapshotManager(workspace_root)          # 默认快照根 <ws>/.verbot/snapshots
    session = manager.begin_checkpoint(task_id, turn_id)
    session.capture_before(path)                       # 写工具调用前
    ... 执行写工具 ...
    session.capture_after(path)                        # 写工具调用后（finally）
    checkpoint_id = session.finish_checkpoint()        # 原子写 manifest

    manager.list_checkpoints(task_id)
    manager.diff_checkpoint(checkpoint_id)
    manager.revert_checkpoint(checkpoint_id, force=False)

安全与语义
----------
- 只快照工作区内、非敏感、非链接的普通文件；单文件 / 文件数 / 总字节有上限；
- before/after 内容都进内容寻址 blob（去重），manifest 原子写；
- revert 先做**全部**冲突与安全校验，冲突时默认一个文件都不写；
- 当前文件已等于 before（重复回滚）视为幂等跳过；不等于 after 且不等于
  before 视为冲突；
- 回滚后更新 manifest 审计字段 ``reverted_at`` / ``reverts``，不删除 checkpoint；
- 不处理 DB/消息/网络等外部副作用（结果中显式标记）。
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from app.workspace import manifest
from app.workspace.diffing import DEFAULT_MAX_DIFF_CHARS, build_diff
from app.workspace.errors import (
    IncompleteCaptureError,
    ManifestError,
    NotARegularFileError,
    SessionStateError,
    SnapshotLimitError,
    StorePathError,
    WorkspaceSnapshotError,
)
from app.workspace.models import (
    Checkpoint,
    CheckpointSummary,
    DiffResult,
    FileSnapshot,
    RevertConflict,
    RevertResult,
)
from app.workspace.paths import WorkspacePathGuard
from app.workspace.storage import (
    BlobStore,
    atomic_write_bytes,
    looks_binary,
    sha256_bytes,
    sha256_file,
)

DEFAULT_MAX_FILE_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_FILES_PER_CHECKPOINT = 100
DEFAULT_MAX_TOTAL_BYTES_PER_CHECKPOINT = 100 * 1024 * 1024


@dataclass(frozen=True)
class _ContentState:
    exists: bool
    sha256: str | None = None
    size: int = 0
    mode: int | None = None
    binary: bool = False


@dataclass(frozen=True)
class _DiskState:
    exists: bool
    is_dir: bool = False
    sha256: str | None = None


@dataclass
class _Pending:
    before: _ContentState
    after: _ContentState | None = None


class CheckpointSession:
    """一个 checkpoint 的捕获会话（非线程安全；由单个任务串行使用）。"""

    def __init__(self, manager: "SnapshotManager", checkpoint: Checkpoint) -> None:
        self._manager = manager
        self._checkpoint = checkpoint
        self._pending: dict[str, _Pending] = {}
        self._finished = False

    @property
    def checkpoint_id(self) -> str:
        return self._checkpoint.checkpoint_id

    @property
    def task_id(self) -> str:
        return self._checkpoint.task_id

    @property
    def captured_paths(self) -> tuple[str, ...]:
        return tuple(sorted(self._pending))

    def capture_before(self, path: str | Path) -> str:
        """记录写前状态并落 before blob；返回规范化的相对路径。

        同一路径重复调用只保留**第一次**的 before（一次 checkpoint 内多次写同一文件）。
        """
        self._ensure_open()
        resolved, rel = self._manager.guard.resolve(path)
        if rel not in self._pending:
            if len(self._pending) >= self._manager.max_files_per_checkpoint:
                raise SnapshotLimitError(
                    f"单 checkpoint 文件数超过上限 {self._manager.max_files_per_checkpoint}"
                )
            self._pending[rel] = _Pending(
                before=self._manager._read_content_state(resolved, rel)
            )
        return rel

    def capture_after(self, path: str | Path) -> str:
        """记录写后状态并落 after blob；返回规范化的相对路径。"""
        self._ensure_open()
        resolved, rel = self._manager.guard.resolve(path)
        pending = self._pending.get(rel)
        if pending is None:
            raise SessionStateError(f"capture_before 尚未记录：{rel}")
        pending.after = self._manager._read_content_state(resolved, rel)
        return rel

    def finish_checkpoint(self, status: str | None = None) -> str:
        """完成 checkpoint 并原子写 manifest，返回 checkpoint id。

        Args:
            status: ``"completed"``（默认）或 ``"partial"``。部分路径缺少
                capture_after 时，必须显式传 ``partial``（这些路径会被丢弃）；
                否则抛 :class:`IncompleteCaptureError`。
        """
        self._ensure_open()
        resolved_status = "completed" if status is None else status
        if resolved_status not in manifest.CHECKPOINT_STATUSES:
            raise ValueError(f"非法 status：{status!r}")

        missing = sorted(rel for rel, pending in self._pending.items() if pending.after is None)
        if missing and resolved_status != "partial":
            raise IncompleteCaptureError(missing)

        snapshots: list[FileSnapshot] = []
        for rel in sorted(self._pending):
            pending = self._pending[rel]
            if pending.after is None:
                continue
            before, after = pending.before, pending.after
            snapshots.append(
                FileSnapshot(
                    path=rel,
                    existed_before=before.exists,
                    before_hash=before.sha256,
                    before_size=before.size,
                    before_mode=before.mode,
                    existed_after=after.exists,
                    after_hash=after.sha256,
                    after_size=after.size,
                    after_mode=after.mode,
                    binary=after.binary if after.exists else before.binary,
                )
            )

        total_bytes = sum(snapshot.before_size + snapshot.after_size for snapshot in snapshots)
        if total_bytes > self._manager.max_total_bytes_per_checkpoint:
            raise SnapshotLimitError(
                f"单 checkpoint 总字节数 {total_bytes} 超过上限 "
                f"{self._manager.max_total_bytes_per_checkpoint}"
            )

        self._checkpoint.files = tuple(snapshots)
        self._checkpoint.status = resolved_status
        manifest.write_checkpoint(self._manager.snapshot_root, self._checkpoint)
        self._finished = True
        return self._checkpoint.checkpoint_id

    def _ensure_open(self) -> None:
        if self._finished:
            raise SessionStateError(f"checkpoint 已 finish：{self.checkpoint_id}")


class SnapshotManager:
    """工作区快照管理器：checkpoint 生命周期、列表、diff、revert。"""

    def __init__(
        self,
        workspace_root: str | Path,
        snapshot_root: str | Path | None = None,
        *,
        max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
        max_files_per_checkpoint: int = DEFAULT_MAX_FILES_PER_CHECKPOINT,
        max_total_bytes_per_checkpoint: int = DEFAULT_MAX_TOTAL_BYTES_PER_CHECKPOINT,
        sensitive_patterns: Iterable[str] | None = None,
        excluded_dirs: Iterable[str] | None = None,
    ) -> None:
        for name, value in (
            ("max_file_bytes", max_file_bytes),
            ("max_files_per_checkpoint", max_files_per_checkpoint),
            ("max_total_bytes_per_checkpoint", max_total_bytes_per_checkpoint),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} 必须为正整数")

        workspace = Path(workspace_root).expanduser()
        if not workspace.exists() or not workspace.is_dir():
            raise WorkspaceSnapshotError(f"工作区不存在或不是目录：{workspace}")
        self.workspace_root = workspace.resolve(strict=True)

        if snapshot_root is None:
            store = self.workspace_root / ".verbot" / "snapshots"
        else:
            store = Path(snapshot_root).expanduser()
            if not store.is_absolute():
                store = self.workspace_root / store
        self.snapshot_root = store.resolve(strict=False)
        if self.snapshot_root == self.workspace_root:
            raise StorePathError(str(self.snapshot_root))

        self.max_file_bytes = max_file_bytes
        self.max_files_per_checkpoint = max_files_per_checkpoint
        self.max_total_bytes_per_checkpoint = max_total_bytes_per_checkpoint
        self.guard = WorkspacePathGuard(
            self.workspace_root,
            store_root=self.snapshot_root,
            sensitive_patterns=sensitive_patterns,
            excluded_dirs=excluded_dirs,
        )
        self.blobs = BlobStore(self.snapshot_root / manifest.BLOBS_DIRNAME)

    # -- checkpoint lifecycle ---------------------------------------------

    def begin_checkpoint(self, task_id: str, turn_id: str | int | None = None) -> CheckpointSession:
        task_id = manifest.validate_task_id(task_id)
        if turn_id is not None and not isinstance(turn_id, (str, int)):
            raise ValueError("turn_id 必须是字符串/整数或 None")
        checkpoint = Checkpoint(
            checkpoint_id=manifest.new_checkpoint_id(),
            task_id=task_id,
            turn_id=None if turn_id is None else str(turn_id),
            created_at=manifest.utc_now(),
            status="open",
            workspace_root=str(self.workspace_root),
            files=(),
        )
        return CheckpointSession(self, checkpoint)

    # -- queries -----------------------------------------------------------

    def list_checkpoints(self, task_id: str | None = None) -> list[CheckpointSummary]:
        return manifest.list_checkpoints(
            self.snapshot_root,
            workspace_root=str(self.workspace_root),
            task_id=task_id,
        )

    def get_checkpoint(self, checkpoint_id: str) -> Checkpoint:
        return manifest.find_checkpoint(
            self.snapshot_root,
            checkpoint_id,
            workspace_root=str(self.workspace_root),
        )

    def diff_checkpoint(
        self,
        checkpoint_id: str,
        *,
        context_lines: int = 3,
        max_chars: int = DEFAULT_MAX_DIFF_CHARS,
    ) -> DiffResult:
        checkpoint = self.get_checkpoint(checkpoint_id)
        for snapshot in checkpoint.files:
            self.guard.validate_relative(snapshot.path)
        return build_diff(
            checkpoint,
            self.blobs,
            context_lines=context_lines,
            max_chars=max_chars,
        )

    # -- revert ------------------------------------------------------------

    def revert_checkpoint(self, checkpoint_id: str, *, force: bool = False) -> RevertResult:
        """按 checkpoint 恢复 before 状态。

        冲突（当前内容既不是 after 也不是 before）时默认返回 ``reverted=False``
        且**不写任何文件**；``force=True`` 才覆盖。已处于 before 状态的文件幂等跳过。
        """
        with manifest.MANIFEST_LOCK:
            checkpoint = self.get_checkpoint(checkpoint_id)
            plans: list[tuple[FileSnapshot, str]] = []
            skipped: list[dict[str, Any]] = []
            conflicts: list[RevertConflict] = []

            for snapshot in checkpoint.files:
                resolved, rel = self.guard.resolve(snapshot.path)
                if rel != snapshot.path:
                    raise ManifestError(f"manifest 路径非规范化：{snapshot.path!r}")
                if not snapshot.changed:
                    skipped.append({"path": rel, "reason": "unchanged"})
                    continue
                disk = self._disk_state(resolved)
                if disk.is_dir:
                    # 目录绝不允许被回滚删除/覆盖（即使 force）。
                    raise NotARegularFileError(rel)
                if self._matches_before(snapshot, disk):
                    skipped.append({"path": rel, "reason": "already_reverted"})
                    continue
                action = "restore" if snapshot.existed_before else "delete"
                if self._matches_after(snapshot, disk):
                    plans.append((snapshot, action))
                    continue
                conflict = RevertConflict(
                    path=rel,
                    reason=self._conflict_reason(snapshot, disk),
                    expected_hash=snapshot.after_hash,
                    current_hash=disk.sha256,
                )
                conflicts.append(conflict)
                if force:
                    plans.append((snapshot, action))

            if conflicts and not force:
                return RevertResult(
                    checkpoint_id=checkpoint.checkpoint_id,
                    reverted=False,
                    forced=False,
                    restored=(),
                    deleted=(),
                    skipped=tuple(skipped),
                    conflicts=tuple(conflicts),
                )

            # 先读齐并校验所有 restore blob，任何损坏都在写文件之前暴露。
            restore_data: dict[str, bytes] = {}
            for snapshot, action in plans:
                if action == "restore":
                    restore_data[snapshot.path] = self.blobs.get(snapshot.before_hash)

            restored: list[str] = []
            deleted: list[str] = []
            for snapshot, action in plans:
                resolved, rel = self.guard.resolve(snapshot.path)
                if rel != snapshot.path:
                    raise ManifestError(f"manifest 路径非规范化：{snapshot.path!r}")
                disk = self._disk_state(resolved)
                if disk.is_dir:
                    raise NotARegularFileError(rel)
                if self._matches_before(snapshot, disk):
                    skipped.append({"path": rel, "reason": "already_reverted"})
                    continue
                if not force and not self._matches_after(snapshot, disk):
                    raise WorkspaceSnapshotError(f"回滚期间文件已变化，已中止：{rel}")

                if action == "restore":
                    atomic_write_bytes(resolved, restore_data[snapshot.path])
                    self._restore_mode(resolved, snapshot.before_mode)
                    restored.append(rel)
                else:
                    if resolved.exists():
                        resolved.unlink()
                    deleted.append(rel)

            reverted_at = manifest.utc_now()
            checkpoint.reverted_at = reverted_at
            checkpoint.reverts.append(
                {
                    "reverted_at": reverted_at,
                    "forced": force,
                    "restored": list(restored),
                    "deleted": list(deleted),
                    "skipped": list(skipped),
                    "conflicts": [conflict.to_dict() for conflict in conflicts],
                }
            )
            manifest.write_checkpoint(self.snapshot_root, checkpoint)

            return RevertResult(
                checkpoint_id=checkpoint.checkpoint_id,
                reverted=True,
                forced=force,
                restored=tuple(restored),
                deleted=tuple(deleted),
                skipped=tuple(skipped),
                conflicts=tuple(conflicts),
            )

    # -- internals ---------------------------------------------------------

    def _read_content_state(self, resolved: Path, rel: str) -> _ContentState:
        if resolved.exists() and resolved.is_dir():
            raise NotARegularFileError(rel)
        try:
            st = resolved.stat()
        except FileNotFoundError:
            return _ContentState(exists=False)
        if not stat.S_ISREG(st.st_mode):
            raise NotARegularFileError(rel)
        if st.st_size > self.max_file_bytes:
            raise SnapshotLimitError(
                f"{rel} 大小 {st.st_size} 超过单文件上限 {self.max_file_bytes} 字节"
            )
        try:
            data = resolved.read_bytes()
        except FileNotFoundError:
            return _ContentState(exists=False)
        if len(data) > self.max_file_bytes:
            raise SnapshotLimitError(
                f"{rel} 大小 {len(data)} 超过单文件上限 {self.max_file_bytes} 字节"
            )
        digest = sha256_bytes(data)
        state = _ContentState(
            exists=True,
            sha256=digest,
            size=len(data),
            mode=stat.S_IMODE(st.st_mode),
            binary=looks_binary(data),
        )
        # 复用已算好的摘要，避免 BlobStore 再哈希一次；data 不挂在 state 上，
        # 防止一个 checkpoint 把最多 100 个文件的内容一直留在内存里。
        self.blobs.put(data, digest=digest)
        return state

    def _disk_state(self, resolved: Path) -> _DiskState:
        if not resolved.exists():
            return _DiskState(exists=False)
        if resolved.is_dir():
            return _DiskState(exists=True, is_dir=True)
        return _DiskState(exists=True, sha256=sha256_file(resolved))

    @staticmethod
    def _matches_before(snapshot: FileSnapshot, disk: _DiskState) -> bool:
        if not snapshot.existed_before:
            return not disk.exists
        return disk.exists and not disk.is_dir and disk.sha256 == snapshot.before_hash

    @staticmethod
    def _matches_after(snapshot: FileSnapshot, disk: _DiskState) -> bool:
        if not snapshot.existed_after:
            return not disk.exists
        return disk.exists and not disk.is_dir and disk.sha256 == snapshot.after_hash

    @staticmethod
    def _conflict_reason(snapshot: FileSnapshot, disk: _DiskState) -> str:
        if disk.is_dir:
            return "path_is_directory"
        if snapshot.existed_after and not disk.exists:
            return "current_missing"
        if not snapshot.existed_after and disk.exists:
            return "path_recreated"
        return "content_changed"

    @staticmethod
    def _restore_mode(resolved: Path, mode: int | None) -> None:
        if mode is None:
            return
        try:
            os.chmod(resolved, mode)
        except OSError:
            pass


__all__ = [
    "CheckpointSession",
    "DEFAULT_MAX_FILES_PER_CHECKPOINT",
    "DEFAULT_MAX_FILE_BYTES",
    "DEFAULT_MAX_TOTAL_BYTES_PER_CHECKPOINT",
    "SnapshotManager",
]