"""Wave 2：AG-4 工作区快照只读证据（Java -> Python 内部 API 的服务层）。

依据契约
--------
- ``contracts/openapi/python-internal.yaml``
  - ``GET /api/v1/tasks/{task_id}/snapshots``
  - ``GET /api/v1/tasks/{task_id}/snapshots/{checkpoint_id}``
- 数据只读：仅读 ``<snapshot_root>/<task_id>/<checkpoint_id>/manifest.json`` 与
  内容寻址 blob，**不写任何文件、不回滚、不触碰当前工作区文件**。

职责边界
--------
- 只做「参数校验 + 快照根解析 + 结果映射」；checkpoint 生命周期、manifest 解析、
  diff 全部复用 :mod:`app.workspace.snapshots` / :mod:`app.workspace.manifest` /
  :mod:`app.workspace.diffing`（不重写）。
- 快照根：优先 ``settings.ag_snapshot_root.strip()``；否则
  ``<settings.sandbox_output_path>/.verbot/snapshots``（与 orchestrator 写快照时一致）。
- ``workspace_path`` 由 Java 从 ``tasks.workspace_path`` 传入，必须为**绝对路径**且
  是已存在目录；与 manifest 的 ``workspace_root`` 规范化后不一致时 **fail-closed**
  返回 409（message 前缀 ``workspace_mismatch``），绝不静默当作「无变更」。

Feature flag 语义
-----------------
- 列表：``ag_snapshot_enabled=false`` → HTTP 200 + ``available=false`` +
  ``reason_code=snapshot_disabled``，**不构造 SnapshotManager**、不校验工作区。
- 详情：契约只声明「详情仅在启用后可读」，未定义关闭时的错误形状；本模块选择
  **HTTP 404**（``NOT_FOUND``）作为关闭时的唯一行为，保证不泄露任何快照证据。
"""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
from typing import Any

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.workspace import manifest
from app.workspace.diffing import DEFAULT_MAX_DIFF_CHARS
from app.workspace.errors import (
    CheckpointNotFoundError,
    InvalidTaskIdError,
    ManifestError,
    WorkspaceSnapshotError,
)
from app.workspace.models import CheckpointSummary, FileDiff
from app.workspace.snapshots import SnapshotManager

#: 列表接口 limit 的硬边界（契约 minimum=1 / maximum=50）。
LIST_LIMIT_MIN = 1
LIST_LIMIT_MAX = 50
DEFAULT_LIST_LIMIT = 20

#: 详情接口 context_lines 的硬边界（契约 minimum=0 / maximum=10）。
CONTEXT_LINES_MIN = 0
CONTEXT_LINES_MAX = 10
DEFAULT_CONTEXT_LINES = 3

#: 详情接口 max_chars 的硬边界（契约 minimum=1 / maximum=500000）。
MAX_CHARS_MIN = 1
MAX_CHARS_MAX = 500_000

WORKSPACE_MISMATCH_PREFIX = "workspace_mismatch"


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------


def _norm_path(value: str) -> str:
    """规范化路径用于跨平台比较（与 manifest 内部校验同一语义）。"""
    return os.path.normcase(os.path.normpath(os.path.abspath(value)))


def _snapshot_enabled() -> bool:
    return bool(getattr(settings, "ag_snapshot_enabled", False))


def _snapshot_root_for(workspace_root: Path) -> Path:
    """解析快照根（与 orchestrator 写快照的解析语义保持一致）。"""
    configured = str(getattr(settings, "ag_snapshot_root", "") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if not candidate.is_absolute():
            candidate = workspace_root / candidate
        return candidate.resolve(strict=False)
    default = Path(settings.sandbox_output_path).expanduser() / ".verbot" / "snapshots"
    return default.resolve(strict=False)


def _validate_workspace(workspace_path: str) -> Path:
    """校验 ``workspace_path``：绝对路径、存在、是目录；否则 400。"""
    text = (workspace_path or "").strip()
    if not text or not os.path.isabs(text):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "workspace_path 必须是已存在的绝对目录路径",
            http_status=400,
        )
    candidate = Path(text).expanduser()
    if not os.path.isabs(str(candidate)):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "workspace_path 必须是已存在的绝对目录路径",
            http_status=400,
        )
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "workspace_path 不存在",
            http_status=400,
        ) from exc
    if not resolved.is_dir():
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "workspace_path 必须是目录",
            http_status=400,
        )
    return resolved


def _task_key(task_id: int) -> str:
    """把契约的整数 task_id 转为 manifest 安全目录名。"""
    try:
        return manifest.validate_task_id(str(task_id))
    except InvalidTaskIdError as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "task_id 非法",
            http_status=400,
        ) from exc


def _clamp_limit(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return DEFAULT_LIST_LIMIT
    return max(LIST_LIMIT_MIN, min(LIST_LIMIT_MAX, value))


def _clamp_context_lines(context_lines: int) -> int:
    try:
        value = int(context_lines)
    except (TypeError, ValueError):
        return DEFAULT_CONTEXT_LINES
    return max(CONTEXT_LINES_MIN, min(CONTEXT_LINES_MAX, value))


def _clamp_max_chars(max_chars: int) -> int:
    try:
        value = int(max_chars)
    except (TypeError, ValueError):
        return DEFAULT_MAX_DIFF_CHARS
    if value <= 0:
        return MAX_CHARS_MIN
    return min(MAX_CHARS_MAX, value)


def _build_manager(workspace_root: Path, snapshot_root: Path) -> SnapshotManager:
    try:
        return SnapshotManager(workspace_root, snapshot_root=snapshot_root)
    except WorkspaceSnapshotError as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "workspace_path 或快照存储不可用",
            http_status=400,
        ) from exc


def _read_manifest_workspace(path: Path) -> str | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    value = payload.get("workspace_root")
    return value if isinstance(value, str) and value else None


def _raise_workspace_mismatch() -> None:
    # 冻结码表没有通用 409 码：沿用项目惯例，40001 + HTTP 409 + message 前缀。
    raise ApiError(
        ErrorCode.PARAM_INVALID,
        f"{WORKSPACE_MISMATCH_PREFIX}: workspace_path 与 checkpoint 的 workspace_root 不一致",
        http_status=409,
    )


def _task_dir_has_manifests(task_dir: Path) -> bool:
    """任务目录下是否存在任何 checkpoint manifest（不跟随链接）。"""
    if not task_dir.is_dir():
        return False
    try:
        for candidate in task_dir.glob(f"*/{manifest.MANIFEST_FILENAME}"):
            if candidate.is_file() and not candidate.is_symlink():
                return True
    except OSError:
        return False
    return False


def _normalize_relative_path(raw: str) -> str:
    """校验单文件 ``path``：只允许 POSIX 相对路径，拒绝绝对路径/``..``/盘符/反斜杠。"""
    text = (raw or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "path 不能为空", http_status=400)
    if "\\" in text or "\x00" in text or ":" in text:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "path 必须是 POSIX 相对路径",
            http_status=400,
        )
    pure = PurePosixPath(text)
    if pure.is_absolute() or any(part == ".." for part in pure.parts):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "path 不得为绝对路径或包含 ..",
            http_status=400,
        )
    return pure.as_posix()


def _summary_to_dict(summary: CheckpointSummary) -> dict[str, Any]:
    counts = summary.change_counts or {}
    return {
        "checkpoint_id": summary.checkpoint_id,
        "turn_id": summary.turn_id,
        "created_at": summary.created_at,
        "status": summary.status,
        "file_count": summary.file_count,
        "change_counts": {
            "added": int(counts.get("added", 0)),
            "modified": int(counts.get("modified", 0)),
            "deleted": int(counts.get("deleted", 0)),
            "unchanged": int(counts.get("unchanged", 0)),
        },
        "reverted_at": summary.reverted_at,
    }


def _file_diff_to_dict(file_diff: FileDiff, max_chars: int) -> dict[str, Any]:
    text = file_diff.text or ""
    diff_truncated = False
    if len(text) > max_chars:
        text = text[:max_chars]
        diff_truncated = True
    return {
        "path": file_diff.path,
        "change_type": file_diff.change_type,
        "binary": bool(file_diff.binary),
        "before_size": int(file_diff.before_size),
        "after_size": int(file_diff.after_size),
        "before_hash": file_diff.before_hash,
        "after_hash": file_diff.after_hash,
        "additions": int(file_diff.additions),
        "deletions": int(file_diff.deletions),
        "diff": text,
        "diff_truncated": diff_truncated,
    }


# ---------------------------------------------------------------------------
# 列表
# ---------------------------------------------------------------------------


def list_task_snapshots(
    task_id: int,
    workspace_path: str,
    limit: int = DEFAULT_LIST_LIMIT,
) -> dict[str, Any]:
    """列出任务的 AG-4 checkpoint 摘要（只读，created_at 倒序）。

    - flag 关闭：返回 ``available=False`` + ``reason_code='snapshot_disabled'``，
      不构造 manager、不校验工作区（契约要求 200，不允许 500）；
    - 无 checkpoint：``available=False`` + ``reason_code='no_checkpoint'``；
      任务目录不存在或为空同属「无 checkpoint」（契约的 404 仅表示资源缺失，
      这里选择 200 + ``no_checkpoint`` 让 Java 侧无需区分「从未快照」与「目录为空」）；
    - 任务目录存在但没有任何匹配 workspace 的 manifest：fail-closed 409
      （message 前缀 ``workspace_mismatch``），绝不静默当成「无变更」；
    - ``limit`` 收敛到 1..50，超出部分丢弃并置 ``truncated=True``。
    """
    if not _snapshot_enabled():
        return {
            "task_id": int(task_id),
            "available": False,
            "snapshot_enabled": False,
            "reason_code": "snapshot_disabled",
            "checkpoints": [],
            "truncated": False,
        }

    workspace_root = _validate_workspace(workspace_path)
    task_key = _task_key(task_id)
    effective_limit = _clamp_limit(limit)
    snapshot_root = _snapshot_root_for(workspace_root)
    manager = _build_manager(workspace_root, snapshot_root)

    summaries = manager.list_checkpoints(task_id=task_key)
    if not summaries:
        if _task_dir_has_manifests(snapshot_root / task_key):
            # 任务目录存在但 manifest 全部来自其他 workspace（或不可读）→ fail-closed。
            _raise_workspace_mismatch()
        return {
            "task_id": int(task_id),
            "available": False,
            "snapshot_enabled": True,
            "reason_code": "no_checkpoint",
            "checkpoints": [],
            "truncated": False,
        }

    truncated = len(summaries) > effective_limit
    checkpoints = [
        _summary_to_dict(summary) for summary in summaries[:effective_limit]
    ]
    return {
        "task_id": int(task_id),
        "available": True,
        "snapshot_enabled": True,
        "reason_code": None,
        "checkpoints": checkpoints,
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# 详情
# ---------------------------------------------------------------------------


def get_task_snapshot(
    task_id: int,
    checkpoint_id: str,
    workspace_path: str,
    path: str | None = None,
    context_lines: int = DEFAULT_CONTEXT_LINES,
    max_chars: int = DEFAULT_MAX_DIFF_CHARS,
) -> dict[str, Any]:
    """读取单个 checkpoint 的文件清单与 unified diff（只读）。

    - flag 关闭：HTTP 404（详情仅在启用后可读，见模块 docstring）；
    - checkpoint 必须属于 ``task_id``，且 manifest.workspace_root 必须与
      ``workspace_path`` 规范化后一致（不一致 409 ``workspace_mismatch``）；
    - ``path`` 只返回该文件（POSIX 相对路径；拒绝绝对路径/``..``；找不到 404）；
    - 单文件 diff 超过 ``max_chars`` 截断并置 ``diff_truncated=True``；
      聚合 ``diff`` 取 ``DiffResult.text``，``truncated`` 取 ``DiffResult.truncated``
      （指定 ``path`` 时聚合值收敛为该文件的 diff/截断标记）；
    - 二进制只保留 :mod:`app.workspace.diffing` 的摘要行，不尝试文本 diff。
    """
    if not _snapshot_enabled():
        raise ApiError(
            ErrorCode.NOT_FOUND,
            "快照功能未启用，无法读取 checkpoint 详情",
            http_status=404,
        )

    workspace_root = _validate_workspace(workspace_path)
    task_key = _task_key(task_id)
    try:
        manifest.validate_checkpoint_id(checkpoint_id)
    except CheckpointNotFoundError as exc:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            "checkpoint 不存在或不属于该任务",
            http_status=404,
        ) from exc

    effective_context = _clamp_context_lines(context_lines)
    effective_max_chars = _clamp_max_chars(max_chars)
    snapshot_root = _snapshot_root_for(workspace_root)

    manifest_file = (
        snapshot_root
        / task_key
        / checkpoint_id
        / manifest.MANIFEST_FILENAME
    )
    if not manifest_file.is_file() or manifest_file.is_symlink():
        raise ApiError(
            ErrorCode.NOT_FOUND,
            "checkpoint 不存在或不属于该任务",
            http_status=404,
        )

    raw_workspace = _read_manifest_workspace(manifest_file)
    if raw_workspace is None:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "checkpoint manifest 不可读",
            http_status=500,
        )
    if _norm_path(raw_workspace) != _norm_path(str(workspace_root)):
        _raise_workspace_mismatch()

    manager = _build_manager(workspace_root, snapshot_root)
    try:
        checkpoint = manager.get_checkpoint(checkpoint_id)
    except CheckpointNotFoundError as exc:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            "checkpoint 不存在或不属于该任务",
            http_status=404,
        ) from exc
    except ManifestError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "checkpoint manifest 无法加载",
            http_status=500,
        ) from exc
    except WorkspaceSnapshotError as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "checkpoint 路径不满足快照安全约束",
            http_status=400,
        ) from exc

    if checkpoint.task_id != task_key:
        raise ApiError(
            ErrorCode.NOT_FOUND,
            "checkpoint 不存在或不属于该任务",
            http_status=404,
        )

    try:
        diff = manager.diff_checkpoint(
            checkpoint_id,
            context_lines=effective_context,
            max_chars=effective_max_chars,
        )
    except ManifestError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "checkpoint manifest 无法加载",
            http_status=500,
        ) from exc
    except WorkspaceSnapshotError as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "checkpoint 路径不满足快照安全约束",
            http_status=400,
        ) from exc

    files = [_file_diff_to_dict(item, effective_max_chars) for item in diff.files]

    if path is not None:
        relative = _normalize_relative_path(path)
        matched = [item for item in files if item["path"] == relative]
        if not matched:
            raise ApiError(
                ErrorCode.NOT_FOUND,
                "checkpoint 中不存在该文件的变更",
                http_status=404,
            )
        files = matched
        aggregate = files[0]["diff"]
        truncated = bool(files[0]["diff_truncated"])
    else:
        aggregate = diff.text
        truncated = bool(diff.truncated)

    return {
        "task_id": int(task_id),
        "checkpoint_id": checkpoint.checkpoint_id,
        "turn_id": checkpoint.turn_id,
        "created_at": checkpoint.created_at,
        "files": files,
        "diff": aggregate,
        "truncated": truncated,
    }


__all__ = [
    "DEFAULT_MAX_DIFF_CHARS",
    "get_task_snapshot",
    "list_task_snapshots",
]