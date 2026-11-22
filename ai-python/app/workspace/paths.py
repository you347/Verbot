"""工作区路径安全守卫（AG-4）。

只允许**工作区根内**的普通文件路径，并拒绝：

- ``..`` 穿越、跨盘、UNC、Windows ADS（``file.txt:stream``）、盘符相对路径；
- 路径链上的符号链接 / junction（不跟随）；
- 敏感文件（``.env*``、``*.pem``、``*.key``、密钥、凭据）与敏感目录
  （``.git``、``.ssh``、``node_modules``、``.verbot`` 等）；
- 快照存储目录自身（防止自我快照递归）。

实现说明：先做**词法** ``normpath`` 包含性判断，再逐段 lstat 拒绝链接，
最后 ``resolve`` 后二次确认仍在根内（双保险）。不依赖 ``file_tools`` /
``sandbox_guard``，本包可独立单测。
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path, PurePosixPath
from typing import Iterable

from app.workspace.errors import (
    PathOutsideWorkspaceError,
    SensitiveFileError,
    StorePathError,
    SymlinkNotAllowedError,
)

#: 卡面要求：``.env*`` / ``*.pem`` / ``*.key``；其余为同类凭据补充。
DEFAULT_SENSITIVE_PATTERNS: tuple[str, ...] = (
    ".env*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "credentials",
    "credentials.json",
)

#: 卡面要求 ``.git`` / ``.ssh`` / ``node_modules``；``.verbot`` 为 Verbot 自身状态目录。
DEFAULT_EXCLUDED_DIRS: tuple[str, ...] = (
    ".git",
    ".ssh",
    ".aws",
    ".gnupg",
    ".verbot",
    "node_modules",
)


def _normcase(value: str) -> str:
    return os.path.normcase(value)


def _is_within(child: Path, root: Path) -> bool:
    """lexical/absolute 包含判断；跨盘返回 False。"""
    try:
        return os.path.commonpath([_normcase(str(child)), _normcase(str(root))]) == _normcase(str(root))
    except ValueError:
        return False


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction is not None and is_junction())
    except OSError:
        return True  # 无法判定 → 按链接处理（fail-closed）


class WorkspacePathGuard:
    """把任意输入路径规范化为工作区内的 (绝对路径, 相对 posix 路径)。"""

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        store_root: str | Path | None = None,
        sensitive_patterns: Iterable[str] | None = None,
        excluded_dirs: Iterable[str] | None = None,
    ) -> None:
        root = Path(workspace_root).expanduser()
        if not root.exists():
            raise PathOutsideWorkspaceError(str(root))
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise PathOutsideWorkspaceError(str(root))
        self.store_root = (
            Path(store_root).expanduser().resolve(strict=False) if store_root is not None else None
        )
        if self.store_root is not None and self.store_root == self.root:
            raise StorePathError(str(self.store_root))
        self.sensitive_patterns = tuple(
            DEFAULT_SENSITIVE_PATTERNS if sensitive_patterns is None else sensitive_patterns
        )
        self.excluded_dirs = {
            name.lower() for name in (DEFAULT_EXCLUDED_DIRS if excluded_dirs is None else excluded_dirs)
        }

    # -- public ------------------------------------------------------------

    def resolve(self, path: str | Path) -> tuple[Path, str]:
        """校验并解析工作区路径。

        Returns:
            ``(resolved_abs_path, rel_posix)``，``rel_posix`` 用于 manifest 持久化。
        """
        lexical = self._lexical(path)
        self._reject_links(lexical)
        try:
            resolved = lexical.resolve(strict=False)
        except OSError as exc:
            raise PathOutsideWorkspaceError(str(path)) from exc
        if not _is_within(resolved, self.root):
            raise PathOutsideWorkspaceError(str(path))
        rel = os.path.relpath(str(resolved), str(self.root))
        rel_posix = Path(rel).as_posix()
        self.validate_relative(rel_posix)
        return resolved, rel_posix

    def validate_relative(self, rel_path: str) -> None:
        """校验 manifest 中的相对路径标签（不碰磁盘）。

        用于 diff/回滚前复核被篡改的 manifest；拒绝绝对路径、``..``、
        反斜杠/ADS、敏感名与存储目录。
        """
        if not isinstance(rel_path, str) or not rel_path:
            raise PathOutsideWorkspaceError(str(rel_path))
        if "\\" in rel_path or "\x00" in rel_path or ":" in rel_path:
            raise PathOutsideWorkspaceError(rel_path)
        parts = rel_path.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise PathOutsideWorkspaceError(rel_path)
        if PurePosixPath(rel_path).is_absolute():
            raise PathOutsideWorkspaceError(rel_path)
        self._assert_not_sensitive(parts)
        if self.store_root is not None:
            candidate = self.root.joinpath(*parts)
            if _is_within(candidate, self.store_root):
                raise StorePathError(rel_path)

    # -- internals ---------------------------------------------------------

    def _lexical(self, path: str | Path) -> Path:
        raw = os.fspath(path)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "strict")
        if not raw.strip():
            raise PathOutsideWorkspaceError("<empty>")

        candidate = Path(raw).expanduser()
        root_text = str(self.root)
        text = str(candidate)

        # Windows ADS：盘符之外出现冒号即拒绝（C:foo 已在下一步按盘符相对拒绝）。
        if os.name == "nt" and ":" in text:
            _, rest = os.path.splitdrive(text)
            if ":" in rest:
                raise PathOutsideWorkspaceError(raw)

        # 盘符相对（C:foo）与 UNC（工作区本身非 UNC 时）。
        if candidate.drive and not candidate.root:
            raise PathOutsideWorkspaceError(raw)
        if text.startswith(("\\\\", "//")) or candidate.is_absolute() and str(candidate.drive).startswith("\\\\"):
            if not root_text.startswith(("\\\\", "//")):
                raise PathOutsideWorkspaceError(raw)

        lexical = candidate if candidate.is_absolute() else self.root / candidate
        lexical = Path(os.path.normpath(str(lexical)))
        if not _is_within(lexical, self.root):
            raise PathOutsideWorkspaceError(raw)
        return lexical

    def _reject_links(self, lexical: Path) -> None:
        rel = os.path.relpath(str(lexical), str(self.root))
        current = self.root
        for part in Path(rel).parts:
            if part in ("", "."):
                continue
            current = current / part
            if _is_link(current):
                raise SymlinkNotAllowedError(str(lexical))

    def _assert_not_sensitive(self, parts: list[str]) -> None:
        for part in parts:
            if part.lower() in self.excluded_dirs:
                raise SensitiveFileError("/".join(parts))
        name = parts[-1].lower()
        for pattern in self.sensitive_patterns:
            if fnmatch.fnmatchcase(name, pattern.lower()):
                raise SensitiveFileError("/".join(parts))


__all__ = [
    "DEFAULT_EXCLUDED_DIRS",
    "DEFAULT_SENSITIVE_PATTERNS",
    "WorkspacePathGuard",
]