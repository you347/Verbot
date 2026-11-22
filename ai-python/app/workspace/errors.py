"""app.workspace 异常体系（AG-4）。

设计约定
--------
- 全部继承 :class:`WorkspaceSnapshotError`，调用方（G-A2）可按基类统一映射为 API 错误；
- 路径类错误额外继承 ``ValueError``，便于调用方区分「参数非法」；
- 不 import ``app.schemas``：本包保持纯标准库，不绑定 HTTP 语义。
"""

from __future__ import annotations

from typing import Iterable


class WorkspaceSnapshotError(Exception):
    """工作区快照/回滚的统一异常基类。"""


class SnapshotPathError(WorkspaceSnapshotError, ValueError):
    """路径不满足快照安全约束。"""


class PathOutsideWorkspaceError(SnapshotPathError):
    """路径不在工作区根内（含 ``..`` 穿越、跨盘、UNC/ADS 拒绝）。"""

    def __init__(self, path: str) -> None:
        super().__init__(f"路径不在工作区内：{path}")
        self.path = path


class StorePathError(SnapshotPathError):
    """路径落在快照存储目录内，禁止自我快照/回滚。"""

    def __init__(self, path: str) -> None:
        super().__init__(f"路径位于快照存储目录内：{path}")
        self.path = path


class SymlinkNotAllowedError(SnapshotPathError):
    """路径链上存在符号链接/junction，拒绝跟随。"""

    def __init__(self, path: str) -> None:
        super().__init__(f"路径包含符号链接，拒绝访问：{path}")
        self.path = path


class SensitiveFileError(SnapshotPathError, PermissionError):
    """敏感文件/目录（密钥、``.env``、``.git``、``node_modules`` 等）禁止快照。"""

    def __init__(self, path: str) -> None:
        super().__init__(f"敏感路径禁止快照：{path}")
        self.path = path


class NotARegularFileError(WorkspaceSnapshotError, ValueError):
    """目标不是普通文件（目录、设备等）。"""

    def __init__(self, path: str) -> None:
        super().__init__(f"目标不是普通文件：{path}")
        self.path = path


class SnapshotLimitError(WorkspaceSnapshotError, ValueError):
    """单文件大小 / 单 checkpoint 文件数 / 总字节数超限。"""


class IncompleteCaptureError(WorkspaceSnapshotError):
    """有 capture_before 但缺少 capture_after 的路径（未声明 partial）。"""

    def __init__(self, paths: Iterable[str]) -> None:
        self.paths = tuple(paths)
        super().__init__(f"以下路径缺少 capture_after：{', '.join(self.paths)}")


class SessionStateError(WorkspaceSnapshotError, RuntimeError):
    """checkpoint 会话状态非法（重复 finish、finish 后捕获等）。"""


class CheckpointNotFoundError(WorkspaceSnapshotError, KeyError):
    """指定的 checkpoint 不存在。"""


class ManifestError(WorkspaceSnapshotError, ValueError):
    """manifest 缺失/损坏/被篡改/属于其他工作区。"""


class BlobIntegrityError(WorkspaceSnapshotError, ValueError):
    """内容寻址 blob 缺失或内容与 sha256 不一致。"""


class InvalidTaskIdError(WorkspaceSnapshotError, ValueError):
    """task_id 不能安全用作目录名。"""


__all__ = [
    "BlobIntegrityError",
    "CheckpointNotFoundError",
    "IncompleteCaptureError",
    "InvalidTaskIdError",
    "ManifestError",
    "NotARegularFileError",
    "PathOutsideWorkspaceError",
    "SensitiveFileError",
    "SessionStateError",
    "SnapshotLimitError",
    "SnapshotPathError",
    "StorePathError",
    "SymlinkNotAllowedError",
    "WorkspaceSnapshotError",
]