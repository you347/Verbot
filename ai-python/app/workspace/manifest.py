"""checkpoint manifest 的序列化、原子落盘与加载（AG-4）。

布局：``<snapshot_root>/<task_id>/<checkpoint_id>/manifest.json``。

约束
----
- manifest 只通过 ``atomic_write_bytes`` 落盘（临时文件 + replace）；
- ``checkpoint_id`` / ``task_id`` 必须是安全目录名，拒绝路径穿越；
- 加载时校验 schema 版本、目录名与字段一致性、``workspace_root`` 归属；
- 扫描时跳过符号链接目录/文件，避免跟随到工作区外。
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.workspace.errors import (
    CheckpointNotFoundError,
    InvalidTaskIdError,
    ManifestError,
    WorkspaceSnapshotError,
)
from app.workspace.models import Checkpoint, CheckpointSummary, FileSnapshot
from app.workspace.storage import atomic_write_bytes

SCHEMA_VERSION = 1

MANIFEST_FILENAME = "manifest.json"
BLOBS_DIRNAME = "blobs"

CHECKPOINT_STATUSES: frozenset[str] = frozenset({"completed", "partial"})

#: 进程内串行化 manifest 读取-修改-写入与回滚落盘（卡面 §4.3 并发约束）。
MANIFEST_LOCK = threading.RLock()

_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CHECKPOINT_ID_RE = re.compile(r"^cp_[0-9A-Za-z_-]{8,64}$")
_RESERVED_WINDOWS_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_checkpoint_id() -> str:
    return f"cp_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{os.urandom(4).hex()}"


def validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not _TASK_ID_RE.fullmatch(task_id):
        raise InvalidTaskIdError(f"非法 task_id：{task_id!r}")
    if task_id.lower() in _RESERVED_WINDOWS_NAMES:
        raise InvalidTaskIdError(f"task_id 为 Windows 保留名：{task_id!r}")
    return task_id


def validate_checkpoint_id(checkpoint_id: str) -> str:
    if not isinstance(checkpoint_id, str) or not _CHECKPOINT_ID_RE.fullmatch(checkpoint_id):
        raise CheckpointNotFoundError(checkpoint_id or "<empty>")
    return checkpoint_id


def manifest_path(snapshot_root: str | Path, task_id: str, checkpoint_id: str) -> Path:
    validate_task_id(task_id)
    validate_checkpoint_id(checkpoint_id)
    return Path(snapshot_root) / task_id / checkpoint_id / MANIFEST_FILENAME


def checkpoint_to_payload(checkpoint: Checkpoint) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "checkpoint_id": checkpoint.checkpoint_id,
        "task_id": checkpoint.task_id,
        "turn_id": checkpoint.turn_id,
        "created_at": checkpoint.created_at,
        "status": checkpoint.status,
        "workspace_root": checkpoint.workspace_root,
        "files": [snapshot.to_dict() for snapshot in checkpoint.files],
        "reverted_at": checkpoint.reverted_at,
        "reverts": list(checkpoint.reverts),
    }


def _norm_workspace(value: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(value)))


def write_checkpoint(snapshot_root: str | Path, checkpoint: Checkpoint) -> Path:
    """原子写 manifest；已存在的同 id manifest 会被整体替换（audit 更新）。"""
    if checkpoint.status not in CHECKPOINT_STATUSES:
        raise ManifestError(f"非法 status：{checkpoint.status!r}")
    path = manifest_path(snapshot_root, checkpoint.task_id, checkpoint.checkpoint_id)
    data = json.dumps(
        checkpoint_to_payload(checkpoint),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ).encode("utf-8") + b"\n"
    with MANIFEST_LOCK:
        atomic_write_bytes(path, data)
    return path


def _load(path: Path, *, workspace_root: str) -> Checkpoint:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"无法读取 manifest：{path}") from exc
    if not isinstance(payload, dict):
        raise ManifestError(f"manifest 根节点必须是对象：{path}")
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ManifestError(f"不支持的 schema_version：{payload.get('schema_version')!r}")

    checkpoint_id = payload.get("checkpoint_id")
    task_id = payload.get("task_id")
    validate_checkpoint_id(checkpoint_id)
    validate_task_id(task_id)
    if path.parent.name != checkpoint_id or path.parent.parent.name != task_id:
        raise ManifestError("manifest 目录名与内容不一致")

    created_at = payload.get("created_at")
    if not isinstance(created_at, str) or not created_at:
        raise ManifestError("created_at 非法")
    status = payload.get("status")
    if status not in CHECKPOINT_STATUSES:
        raise ManifestError(f"status 非法：{status!r}")
    turn_id = payload.get("turn_id")
    if turn_id is not None and not isinstance(turn_id, str):
        raise ManifestError("turn_id 必须为字符串或 null")

    raw_workspace = payload.get("workspace_root")
    if not isinstance(raw_workspace, str) or _norm_workspace(raw_workspace) != _norm_workspace(workspace_root):
        raise ManifestError("checkpoint 属于其他工作区")

    raw_files = payload.get("files")
    if not isinstance(raw_files, list):
        raise ManifestError("files 必须为数组")
    files = tuple(FileSnapshot.from_dict(item) for item in raw_files)
    if len({snapshot.path for snapshot in files}) != len(files):
        raise ManifestError("files 中存在重复路径")

    reverted_at = payload.get("reverted_at")
    if reverted_at is not None and not isinstance(reverted_at, str):
        raise ManifestError("reverted_at 必须为字符串或 null")
    raw_reverts = payload.get("reverts", [])
    if not isinstance(raw_reverts, list) or not all(isinstance(item, dict) for item in raw_reverts):
        raise ManifestError("reverts 必须为对象数组")

    return Checkpoint(
        checkpoint_id=checkpoint_id,
        task_id=task_id,
        turn_id=turn_id,
        created_at=created_at,
        status=status,
        workspace_root=str(Path(workspace_root)),
        files=files,
        reverted_at=reverted_at,
        reverts=list(raw_reverts),
    )


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction is not None and is_junction())
    except OSError:
        return True


def _iter_manifest_paths(snapshot_root: Path) -> Iterator[Path]:
    root = Path(snapshot_root)
    if not root.is_dir():
        return
    for task_dir in sorted(root.iterdir()):
        if task_dir.name == BLOBS_DIRNAME or _is_link(task_dir) or not task_dir.is_dir():
            continue
        for checkpoint_dir in sorted(task_dir.iterdir()):
            if _is_link(checkpoint_dir) or not checkpoint_dir.is_dir():
                continue
            candidate = checkpoint_dir / MANIFEST_FILENAME
            if candidate.is_file() and not _is_link(candidate):
                yield candidate


def find_checkpoint(
    snapshot_root: str | Path,
    checkpoint_id: str,
    *,
    workspace_root: str,
) -> Checkpoint:
    validate_checkpoint_id(checkpoint_id)
    for path in _iter_manifest_paths(Path(snapshot_root)):
        if path.parent.name != checkpoint_id:
            continue
        return _load(path, workspace_root=workspace_root)
    raise CheckpointNotFoundError(checkpoint_id)


def list_checkpoints(
    snapshot_root: str | Path,
    *,
    workspace_root: str,
    task_id: str | None = None,
) -> list[CheckpointSummary]:
    if task_id is not None:
        validate_task_id(task_id)
    summaries: list[CheckpointSummary] = []
    for path in _iter_manifest_paths(Path(snapshot_root)):
        if task_id is not None and path.parent.parent.name != task_id:
            continue
        try:
            checkpoint = _load(path, workspace_root=workspace_root)
        except (WorkspaceSnapshotError, OSError):
            continue
        summaries.append(checkpoint.summary())
    summaries.sort(key=lambda item: (item.created_at, item.checkpoint_id), reverse=True)
    return summaries


def load_checkpoint_by_path(path: str | Path, *, workspace_root: str) -> Checkpoint:
    return _load(Path(path), workspace_root=workspace_root)


__all__ = [
    "BLOBS_DIRNAME",
    "CHECKPOINT_STATUSES",
    "MANIFEST_FILENAME",
    "MANIFEST_LOCK",
    "SCHEMA_VERSION",
    "checkpoint_to_payload",
    "find_checkpoint",
    "list_checkpoints",
    "load_checkpoint_by_path",
    "manifest_path",
    "new_checkpoint_id",
    "utc_now",
    "validate_checkpoint_id",
    "validate_task_id",
    "write_checkpoint",
]