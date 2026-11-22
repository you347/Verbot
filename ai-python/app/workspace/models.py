"""快照/checkpoint/diff/revert 的数据模型（AG-4）。

manifest 持久化字段与卡面 §4.1 对齐：
``Checkpoint(checkpoint_id, task_id, turn_id, created_at, files, status)``；
``FileSnapshot(path, before_hash, before_size, before_mode?, after_hash?,
after_size?, existed_before, existed_after)``。

本模块只做结构与一致性校验，不碰磁盘；路径安全由 ``paths.WorkspacePathGuard``
在 diff/revert 入口复核。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from app.workspace.errors import ManifestError
from app.workspace.storage import is_sha256_hex

CHANGE_TYPES: frozenset[str] = frozenset({"added", "deleted", "modified", "unchanged"})


def _require_bool(payload: dict[str, Any], key: str) -> bool:
    value = payload.get(key)
    if not isinstance(value, bool):
        raise ManifestError(f"字段 {key} 必须为布尔值")
    return value


def _require_int(payload: dict[str, Any], key: str, *, minimum: int = 0) -> int:
    value = payload.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ManifestError(f"字段 {key} 必须为 >= {minimum} 的整数")
    return value


def _optional_hash(payload: dict[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not is_sha256_hex(value):
        raise ManifestError(f"字段 {key} 不是合法 sha256")
    return value


def _optional_mode(payload: dict[str, Any], key: str) -> int | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0o7777:
        raise ManifestError(f"字段 {key} 不是合法权限位")
    return value


def _validate_manifest_rel_path(path: Any) -> str:
    if not isinstance(path, str) or not path:
        raise ManifestError("快照路径必须为非空字符串")
    if "\\" in path or "\x00" in path or ":" in path:
        raise ManifestError(f"快照路径含非法字符：{path!r}")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ManifestError(f"快照路径不是规范相对路径：{path!r}")
    if PurePosixPath(path).is_absolute():
        raise ManifestError(f"快照路径不得为绝对路径：{path!r}")
    return path


@dataclass(frozen=True)
class FileSnapshot:
    path: str
    existed_before: bool
    before_hash: str | None
    before_size: int
    before_mode: int | None
    existed_after: bool
    after_hash: str | None
    after_size: int
    after_mode: int | None
    binary: bool

    def __post_init__(self) -> None:
        _validate_manifest_rel_path(self.path)
        if self.existed_before:
            if not is_sha256_hex(self.before_hash or ""):
                raise ManifestError(f"{self.path}: existed_before=True 但 before_hash 非法")
            if self.before_size < 0 or isinstance(self.before_size, bool):
                raise ManifestError(f"{self.path}: before_size 非法")
        else:
            if self.before_hash is not None or self.before_size != 0:
                raise ManifestError(f"{self.path}: 文件不存在时 before_hash/before_size 必须为空/0")
        if not isinstance(self.before_mode, (int, type(None))) or (
            isinstance(self.before_mode, int) and not 0 <= self.before_mode <= 0o7777
        ):
            raise ManifestError(f"{self.path}: before_mode 非法")

        if self.existed_after:
            if not is_sha256_hex(self.after_hash or ""):
                raise ManifestError(f"{self.path}: existed_after=True 但 after_hash 非法")
            if self.after_size < 0 or isinstance(self.after_size, bool):
                raise ManifestError(f"{self.path}: after_size 非法")
        else:
            if self.after_hash is not None or self.after_size != 0:
                raise ManifestError(f"{self.path}: 文件不存在时 after_hash/after_size 必须为空/0")
        if not isinstance(self.after_mode, (int, type(None))) or (
            isinstance(self.after_mode, int) and not 0 <= self.after_mode <= 0o7777
        ):
            raise ManifestError(f"{self.path}: after_mode 非法")
        if not isinstance(self.binary, bool):
            raise ManifestError(f"{self.path}: binary 必须为布尔值")

    @property
    def changed(self) -> bool:
        if self.existed_before != self.existed_after:
            return True
        return self.before_hash != self.after_hash

    @property
    def change_type(self) -> str:
        if not self.existed_before and self.existed_after:
            return "added"
        if self.existed_before and not self.existed_after:
            return "deleted"
        return "modified" if self.changed else "unchanged"

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "existed_before": self.existed_before,
            "before_hash": self.before_hash,
            "before_size": self.before_size,
            "before_mode": self.before_mode,
            "existed_after": self.existed_after,
            "after_hash": self.after_hash,
            "after_size": self.after_size,
            "after_mode": self.after_mode,
            "binary": self.binary,
        }

    @classmethod
    def from_dict(cls, payload: Any) -> "FileSnapshot":
        if not isinstance(payload, dict):
            raise ManifestError("files[] 必须为对象")
        snapshot = cls(
            path=_validate_manifest_rel_path(payload.get("path")),
            existed_before=_require_bool(payload, "existed_before"),
            before_hash=_optional_hash(payload, "before_hash"),
            before_size=_require_int(payload, "before_size"),
            before_mode=_optional_mode(payload, "before_mode"),
            existed_after=_require_bool(payload, "existed_after"),
            after_hash=_optional_hash(payload, "after_hash"),
            after_size=_require_int(payload, "after_size"),
            after_mode=_optional_mode(payload, "after_mode"),
            binary=_require_bool(payload, "binary"),
        )
        return snapshot


@dataclass
class Checkpoint:
    checkpoint_id: str
    task_id: str
    turn_id: str | None
    created_at: str
    status: str
    workspace_root: str
    files: tuple[FileSnapshot, ...] = ()
    reverted_at: str | None = None
    reverts: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> "CheckpointSummary":
        counts = {"added": 0, "modified": 0, "deleted": 0, "unchanged": 0}
        for snapshot in self.files:
            counts[snapshot.change_type] += 1
        return CheckpointSummary(
            checkpoint_id=self.checkpoint_id,
            task_id=self.task_id,
            turn_id=self.turn_id,
            created_at=self.created_at,
            status=self.status,
            file_count=len(self.files),
            change_counts=counts,
            reverted_at=self.reverted_at,
        )


@dataclass(frozen=True)
class CheckpointSummary:
    checkpoint_id: str
    task_id: str
    turn_id: str | None
    created_at: str
    status: str
    file_count: int
    change_counts: dict[str, int]
    reverted_at: str | None


@dataclass(frozen=True)
class FileDiff:
    path: str
    change_type: str
    binary: bool
    before_size: int
    after_size: int
    before_hash: str | None
    after_hash: str | None
    text: str
    additions: int
    deletions: int


@dataclass(frozen=True)
class DiffResult:
    checkpoint_id: str
    files: tuple[FileDiff, ...]
    text: str
    truncated: bool


@dataclass(frozen=True)
class RevertConflict:
    path: str
    reason: str
    expected_hash: str | None
    current_hash: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "reason": self.reason,
            "expected_hash": self.expected_hash,
            "current_hash": self.current_hash,
        }


@dataclass(frozen=True)
class RevertResult:
    checkpoint_id: str
    reverted: bool
    forced: bool
    restored: tuple[str, ...]
    deleted: tuple[str, ...]
    skipped: tuple[dict[str, Any], ...]
    conflicts: tuple[RevertConflict, ...]
    external_side_effects_not_reverted: bool = True


__all__ = [
    "CHANGE_TYPES",
    "Checkpoint",
    "CheckpointSummary",
    "DiffResult",
    "FileDiff",
    "FileSnapshot",
    "RevertConflict",
    "RevertResult",
]