"""工作区轻量索引（路径/大小/mtime/标题/前若干行）—— AG-2 §4.2。

策略
----
- 用 ``os.walk(followlinks=False)`` 遍历；**不跟随符号链接/junction**（文件/目录都跳过）；
- 忽略目录：``.git`` / ``node_modules`` / ``.venv`` / ``venv`` / ``dist`` / ``build``
  / ``__pycache__`` / ``.pytest_cache`` / ``data`` / ``output`` / ``.run``，以及
  相对路径 ``.verbot/snapshots``；``ignore`` 参数可追加（目录名或相对路径）；
- 敏感文件（``.env*`` / ``*.pem`` / ``*.key`` / ``*.p12`` / ``*.jks`` /
  ``credentials*`` / ``secrets*`` / ``*.sqlite`` / ``*.db``）与 ``.ssh`` 目录：
  **只保留路径/大小/mtime 元数据，不读取内容**；
- 文件条目：``path``（相对 posix）/``size``/``mtime``/``ext``/``headings``/
  ``head``（前 N 字符，已做启发式密钥擦除）；二进制文件只留元数据；
- 数量/扫描/单文件上限；超限在索引或条目上标 ``truncated``；条目按路径排序；
- 索引可 ``to_dict()`` 后 JSON 序列化（``from_dict`` 可还原），本卡不写磁盘缓存；
- 纯本地只读，无网络、无 LLM、无第三方依赖。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .security import (
    SENSITIVE_DIR_NAMES,
    is_sensitive_relpath,
    looks_binary,
    scrub_secrets,
)

DEFAULT_MAX_FILES = 2000
DEFAULT_MAX_FILE_BYTES = 256 * 1024
DEFAULT_HEAD_CHARS = 800
DEFAULT_MAX_HEADINGS = 20
#: 防御性扫描上限（只统计文件名，不读内容）；命中后索引标记 truncated。
DEFAULT_MAX_SCAN_ENTRIES = 200_000

#: 默认忽略目录（小写比较）。
DEFAULT_IGNORE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "dist",
        "build",
        "__pycache__",
        ".pytest_cache",
        "data",
        "output",
        ".run",
    }
)
#: 默认忽略相对路径（精确匹配，小写比较）。
DEFAULT_IGNORE_RELPATHS: frozenset[str] = frozenset({".verbot/snapshots"})

MARKDOWN_EXTENSIONS: frozenset[str] = frozenset({".md", ".markdown", ".mdx"})
#: 使用通用注释前缀提取标题的代码扩展名（“简单代码注释符号”）。
COMMENT_CODE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".vue",
        ".java",
        ".kt",
        ".kts",
        ".go",
        ".rs",
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".swift",
        ".scala",
        ".sh",
        ".bash",
        ".zsh",
        ".ps1",
        ".bat",
        ".cmd",
        ".sql",
        ".lua",
        ".r",
        ".pl",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".gradle",
    }
)

_COMMENT_PREFIXES: tuple[str, ...] = ("//", "/*", "*/", "*", "#", "--", ";", "<!--")
_MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_QUERY_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass
class IndexEntry:
    """索引中的一个文件条目（内容只保留受限 head 与标题）。"""

    path: str
    size: int = 0
    mtime: float = 0.0
    ext: str = ""
    headings: list[str] = field(default_factory=list)
    head: str = ""
    binary: bool = False
    sensitive: bool = False
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "mtime": self.mtime,
            "ext": self.ext,
            "headings": list(self.headings),
            "head": self.head,
            "binary": self.binary,
            "sensitive": self.sensitive,
            "truncated": self.truncated,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IndexEntry":
        return cls(
            path=str(data.get("path", "")),
            size=int(data.get("size", 0) or 0),
            mtime=float(data.get("mtime", 0.0) or 0.0),
            ext=str(data.get("ext", "")),
            headings=[str(item) for item in data.get("headings", [])],
            head=str(data.get("head", "")),
            binary=bool(data.get("binary", False)),
            sensitive=bool(data.get("sensitive", False)),
            truncated=bool(data.get("truncated", False)),
        )


@dataclass
class SearchHit:
    """``search_index`` 命中（带 score 与 citation，可直接 JSON 序列化）。"""

    path: str
    score: int
    citation: str
    head: str = ""
    headings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "score": self.score,
            "citation": self.citation,
            "head": self.head,
            "headings": list(self.headings),
        }


@dataclass
class WorkspaceIndex:
    """工作区索引（可 JSON 化；``truncated`` 表示因数量/扫描上限有文件未纳入）。"""

    root: str
    entries: list[IndexEntry] = field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.entries)

    def lookup(self, path: str) -> IndexEntry | None:
        """按相对路径精确查找条目（``/`` 或 ``\\`` 均可，忽略前导 ``./``）。"""
        wanted = _normalize_rel(path)
        for entry in self.entries:
            if entry.path == wanted:
                return entry
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "entries": [entry.to_dict() for entry in self.entries],
            "truncated": self.truncated,
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkspaceIndex":
        return cls(
            root=str(data.get("root", "")),
            entries=[
                IndexEntry.from_dict(item) for item in data.get("entries", [])
            ],
            truncated=bool(data.get("truncated", False)),
            warnings=[str(item) for item in data.get("warnings", [])],
        )


def _normalize_rel(path: str | Path) -> str:
    token = str(path).replace("\\", "/")
    while token.startswith("./"):
        token = token[2:]
    return token


def _is_link_path(path: Path) -> bool:
    """符号链接或 Windows junction（reparse point）；两种都不跟随。"""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction()) if callable(is_junction) else False
    except OSError:
        return False


def _split_ignore(ignore: Iterable[str] | None) -> tuple[set[str], set[str]]:
    names: set[str] = set()
    relatives: set[str] = set()
    for item in ignore or ():
        token = _normalize_rel(item).strip().strip("/")
        if not token:
            continue
        if "/" in token:
            relatives.add(token.lower())
        else:
            names.add(token.lower())
    return names, relatives


def _extract_headings(text: str, ext: str, limit: int) -> list[str]:
    """Markdown ``#`` 标题 / 代码注释首行；去重、保序、截断到 ``limit``。"""
    headings: list[str] = []
    seen: set[str] = set()

    def push(candidate: str) -> None:
        cleaned = candidate.strip().strip("*").strip()
        if len(cleaned) < 3 or len(cleaned) > 120:
            return
        if not any(char.isalnum() for char in cleaned):
            return
        if cleaned in seen:
            return
        seen.add(cleaned)
        headings.append(cleaned)

    if ext in MARKDOWN_EXTENSIONS:
        for line in text.splitlines():
            match = _MARKDOWN_HEADING_RE.match(line)
            if match:
                push(match.group(1))
            if len(headings) >= limit:
                break
        return headings

    if ext in COMMENT_CODE_EXTENSIONS:
        for line in text.splitlines():
            stripped = line.strip()
            for prefix in _COMMENT_PREFIXES:
                if stripped.startswith(prefix):
                    push(stripped[len(prefix) :])
                    break
            if len(headings) >= limit:
                break
    return headings


def _make_entry(
    path: Path,
    root: Path,
    *,
    max_file_bytes: int,
    head_chars: int,
    max_headings: int,
    warnings: list[str] | None = None,
) -> IndexEntry | None:
    """把单个文件转成条目；敏感文件只 stat 不读，失败返回 ``None``。"""
    rel = path.relative_to(root).as_posix()
    try:
        stat = path.stat()
    except OSError as exc:
        if warnings is not None:
            warnings.append(f"index: stat failed: {rel} ({type(exc).__name__})")
        return None

    entry = IndexEntry(
        path=rel,
        size=int(stat.st_size),
        mtime=float(stat.st_mtime),
        ext=path.suffix.lower(),
    )
    if is_sensitive_relpath(rel):
        entry.sensitive = True
        return entry

    try:
        with path.open("rb") as handle:
            raw = handle.read(max_file_bytes + 1)
    except OSError as exc:
        if warnings is not None:
            warnings.append(f"index: read failed: {rel} ({type(exc).__name__})")
        return None

    entry.truncated = len(raw) > max_file_bytes
    raw = raw[:max_file_bytes]
    if looks_binary(raw):
        entry.binary = True
        return entry

    text = raw.decode("utf-8-sig", errors="replace")
    entry.head = scrub_secrets(text[:head_chars])
    entry.headings = _extract_headings(text, entry.ext, max_headings)
    return entry


def build_index(
    root: str | Path,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ignore: Iterable[str] | None = None,
    head_chars: int = DEFAULT_HEAD_CHARS,
    max_headings: int = DEFAULT_MAX_HEADINGS,
    max_scan_entries: int = DEFAULT_MAX_SCAN_ENTRIES,
) -> WorkspaceIndex:
    """构建工作区轻量索引。

    参数
    ----
    root:            工作区根目录（必须存在且为目录，否则 ``ValueError``）。
    max_files:       纳入条目的文件数上限。
    max_file_bytes:  单文件内容读取上限（超出时条目标 ``truncated``）。
    ignore:          追加忽略项：目录名（如 ``"vendor"``）或相对路径（如 ``"a/b"``）。
    head_chars:      每条目 head 保留的最大字符数。
    max_headings:    每条目标题数上限。
    max_scan_entries: 防御性扫描文件数上限（只统计路径，不读内容）。

    返回 ``WorkspaceIndex``；条目按相对路径升序，保证确定性。
    """
    if max_files <= 0:
        raise ValueError("max_files must be positive")
    if max_file_bytes <= 0:
        raise ValueError("max_file_bytes must be positive")
    if head_chars <= 0:
        raise ValueError("head_chars must be positive")
    if max_headings < 0:
        raise ValueError("max_headings must be non-negative")
    if max_scan_entries <= 0:
        raise ValueError("max_scan_entries must be positive")

    root_path = Path(str(root))
    try:
        root_resolved = root_path.resolve(strict=True)
    except (OSError, ValueError) as exc:
        raise ValueError(f"workspace root does not exist: {root_path.as_posix()}") from exc
    if not root_resolved.is_dir():
        raise ValueError(f"workspace root is not a directory: {root_path.as_posix()}")

    extra_names, extra_relatives = _split_ignore(ignore)
    warnings: list[str] = []
    candidates: list[Path] = []
    scan_capped = False
    scanned = 0

    for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        dir_path = Path(dirpath)
        rel_dir = dir_path.relative_to(root_resolved).as_posix()
        kept_dirs: list[str] = []
        for name in sorted(dirnames):
            child = dir_path / name
            child_rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            lowered = name.lower()
            if _is_link_path(child):
                warnings.append(f"index: link dir not followed: {child_rel}")
                continue
            if (
                lowered in DEFAULT_IGNORE_DIRS
                or lowered in extra_names
                or lowered in SENSITIVE_DIR_NAMES
                or child_rel.lower() in DEFAULT_IGNORE_RELPATHS
                or child_rel.lower() in extra_relatives
            ):
                continue
            kept_dirs.append(name)
        dirnames[:] = kept_dirs

        for name in sorted(filenames):
            child = dir_path / name
            child_rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if scanned >= max_scan_entries:
                scan_capped = True
                break
            if _is_link_path(child):
                warnings.append(f"index: link file not followed: {child_rel}")
                continue
            candidates.append(child)
            scanned += 1
        if scan_capped:
            break

    candidates.sort(key=lambda path: path.relative_to(root_resolved).as_posix())

    selected = candidates[:max_files]
    count_truncated = len(candidates) > max_files
    if count_truncated:
        warnings.append(
            f"index: file count capped at {max_files} (found {len(candidates)})"
        )
    if scan_capped:
        warnings.append(f"index: scan capped at {max_scan_entries} entries")

    entries: list[IndexEntry] = []
    for path in selected:
        entry = _make_entry(
            path,
            root_resolved,
            max_file_bytes=max_file_bytes,
            head_chars=head_chars,
            max_headings=max_headings,
            warnings=warnings,
        )
        if entry is not None:
            entries.append(entry)

    return WorkspaceIndex(
        root=root_resolved.as_posix(),
        entries=entries,
        truncated=count_truncated or scan_capped,
        warnings=warnings,
    )


def read_path_entry(
    root: str | Path,
    rel_path: str | Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    head_chars: int = DEFAULT_HEAD_CHARS,
    max_headings: int = DEFAULT_MAX_HEADINGS,
) -> IndexEntry | None:
    """按相对路径读取单个文件条目（与 ``build_index`` 同一安全策略）。

    - 绝对路径、``..`` 逃逸、符号链接、目录、缺失文件 → ``None``；
    - 敏感文件返回**元数据条目**（``sensitive=True``、``head=""``），不读内容；
    - 用于 compose 读取目标文件；不读取 ignored 目录策略内的文件不做额外限制
      （目标文件由调用方显式点名，例如任务写入的 ``output/`` 文件）。
    """
    if max_file_bytes <= 0 or head_chars <= 0 or max_headings < 0:
        raise ValueError("invalid content limits")

    root_path = Path(str(root))
    try:
        root_resolved = root_path.resolve(strict=True)
    except (OSError, ValueError):
        return None
    if not root_resolved.is_dir():
        return None

    raw = Path(str(rel_path))
    if raw.is_absolute():
        return None
    normalized = Path(os.path.normpath(str(raw)))
    if normalized.is_absolute() or ".." in normalized.parts or not normalized.parts:
        return None

    absolute = root_resolved / normalized
    if _is_link_path(absolute):
        return None
    try:
        resolved = absolute.resolve(strict=True)
        resolved.relative_to(root_resolved)
    except (OSError, ValueError):
        return None
    if not resolved.is_file():
        return None

    return _make_entry(
        resolved,
        root_resolved,
        max_file_bytes=max_file_bytes,
        head_chars=head_chars,
        max_headings=max_headings,
    )


def _tokenize_query(query: str) -> list[str]:
    return [token.lower() for token in _QUERY_TOKEN_RE.findall(query or "")]


def search_index(
    index: WorkspaceIndex | None,
    query: str,
    limit: int = 10,
) -> list[SearchHit]:
    """纯关键词/路径匹配（大小写不敏感、按空白/标点分词），返回带 score/citation 的命中。

    打分（确定性）：路径命中 3 分/词 + basename 额外 1 分 + 标题 2 分 + head 1 分，
    整串查询命中路径额外 2 分；按 ``(-score, path)`` 排序后取 ``limit``。
    空查询/空索引返回 ``[]``；**不做 embedding、不调外部服务**。
    """
    if index is None or limit <= 0:
        return []
    tokens = _tokenize_query(query)
    if not tokens:
        return []
    phrase = (query or "").strip().lower()

    hits: list[SearchHit] = []
    for entry in index.entries:
        path_lower = entry.path.lower()
        name_lower = path_lower.rsplit("/", 1)[-1]
        headings_lower = "\n".join(entry.headings).lower()
        head_lower = entry.head.lower()

        score = 0
        for token in tokens:
            if token in path_lower:
                score += 3
            if token in name_lower:
                score += 1
            if token in headings_lower:
                score += 2
            if token in head_lower:
                score += 1
        if len(phrase) >= 2 and phrase in path_lower:
            score += 2
        if score <= 0:
            continue
        hits.append(
            SearchHit(
                path=entry.path,
                score=score,
                citation=entry.path,
                head=entry.head,
                headings=list(entry.headings),
            )
        )

    hits.sort(key=lambda hit: (-hit.score, hit.path))
    return hits[:limit]


__all__ = [
    "COMMENT_CODE_EXTENSIONS",
    "DEFAULT_HEAD_CHARS",
    "DEFAULT_IGNORE_DIRS",
    "DEFAULT_IGNORE_RELPATHS",
    "DEFAULT_MAX_FILES",
    "DEFAULT_MAX_FILE_BYTES",
    "DEFAULT_MAX_HEADINGS",
    "DEFAULT_MAX_SCAN_ENTRIES",
    "IndexEntry",
    "MARKDOWN_EXTENSIONS",
    "SearchHit",
    "WorkspaceIndex",
    "build_index",
    "read_path_entry",
    "search_index",
]