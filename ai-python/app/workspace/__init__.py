"""工作区文件快照 / Diff / Revert（AG-4 纯核心）。

公开入口：

- :class:`SnapshotManager` —— checkpoint 生命周期、列表、diff、revert；
- :class:`CheckpointSession` —— 写工具前后的 ``capture_before`` / ``capture_after``
  与 ``finish_checkpoint``；
- 数据模型与异常类型。

本包零第三方依赖、不调 LLM/网络、不改 ``orchestrator`` / ``file_tools`` /
``config`` / contracts；接入由 G-A2 完成。
"""

from app.workspace.diffing import DEFAULT_MAX_DIFF_CHARS, build_diff
from app.workspace.errors import (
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
    SnapshotPathError,
    StorePathError,
    SymlinkNotAllowedError,
    WorkspaceSnapshotError,
)
from app.workspace.models import (
    Checkpoint,
    CheckpointSummary,
    DiffResult,
    FileDiff,
    FileSnapshot,
    RevertConflict,
    RevertResult,
)
from app.workspace.snapshots import (
    DEFAULT_MAX_FILES_PER_CHECKPOINT,
    DEFAULT_MAX_FILE_BYTES,
    DEFAULT_MAX_TOTAL_BYTES_PER_CHECKPOINT,
    CheckpointSession,
    SnapshotManager,
)

__all__ = [
    "BlobIntegrityError",
    "Checkpoint",
    "CheckpointNotFoundError",
    "CheckpointSession",
    "CheckpointSummary",
    "DEFAULT_MAX_DIFF_CHARS",
    "DEFAULT_MAX_FILES_PER_CHECKPOINT",
    "DEFAULT_MAX_FILE_BYTES",
    "DEFAULT_MAX_TOTAL_BYTES_PER_CHECKPOINT",
    "DiffResult",
    "FileDiff",
    "FileSnapshot",
    "IncompleteCaptureError",
    "InvalidTaskIdError",
    "ManifestError",
    "NotARegularFileError",
    "PathOutsideWorkspaceError",
    "RevertConflict",
    "RevertResult",
    "SensitiveFileError",
    "SessionStateError",
    "SnapshotLimitError",
    "SnapshotManager",
    "SnapshotPathError",
    "StorePathError",
    "SymlinkNotAllowedError",
    "WorkspaceSnapshotError",
    "build_diff",
]