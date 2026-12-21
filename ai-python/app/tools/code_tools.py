"""精确编辑与代码检索工具。

覆盖：
- ``file_edit``：工作区/产出目录内按精确文本替换（默认要求唯一命中）；
- ``apply_patch``：标准 unified diff 补丁应用（多 hunk、上下文校验、原子写回）；
- ``grep``：按内容/正则检索文本，返回文件、行号、列号与预览；
- ``code_search``：按符号检索定义与引用，返回可排序的结构化命中。

安全边界与 ``file_write`` / ``file_read`` 一致：路径必须落在当前工作区或产出目录，
写操作走类型/大小校验与原子替换；检索跳过二进制、密钥文件和常见生成目录。
"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from app.core.config import settings
from app.safety.sandbox_guard import (
    PathNotAllowedError,
    assert_file_size_allowed,
    assert_file_type_allowed,
    is_path_allowed,
    normalize_agent_path,
    resolve_safe_path,
)
from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit
from app.tools.file_tools import _atomic_write, _decode_text, _elapsed_ms

logger = logging.getLogger(__name__)

#: 代码/文本扩展（用于避免把二进制当文本编辑）
_TEXT_SUFFIXES = frozenset(
    {
        ".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl",
        ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml", ".html",
        ".htm", ".css", ".scss", ".sass", ".less", ".js", ".jsx", ".ts", ".tsx",
        ".vue", ".svelte", ".py", ".pyi", ".java", ".kt", ".kts", ".go", ".rs",
        ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".swift",
        ".sh", ".bash", ".zsh", ".ps1", ".sql", ".proto", ".graphql", ".gql",
        ".dockerfile", ".env.example", ".gitignore", ".editorconfig",
    }
)

#: 检索时跳过的目录（生成物/依赖/版本库）
_SKIP_DIRS = frozenset(
    {
        ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
        "dist", "build", "target", "coverage", ".next", ".nuxt", ".run",
        ".worktrees", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea",
        ".vscode-test",
    }
)

#: 检索时跳过的敏感文件（避免 .env/私钥进入模型上下文）
_SECRET_FILES = frozenset(
    {
        ".env", ".netrc", ".npmrc", ".pgpass", ".git-credentials", ".htpasswd",
        "credentials", "secrets", "secret", "id_rsa", "id_ed25519", "id_ecdsa",
        "id_dsa",
    }
)
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".ppk", ".kdbx")

#: 单文件检索上限（超过跳过，避免把大日志读进内存）
_SEARCH_MAX_FILE_BYTES = 2 * 1024 * 1024
#: 单次检索最多扫描文件数
_SEARCH_MAX_FILES = 5000
#: 单次检索最多返回命中数
_SEARCH_MAX_RESULTS = 200
#: 预览单行最大字符数
_PREVIEW_MAX_CHARS = 500


def _is_secret_file(path: Path) -> bool:
    name = path.name.lower()
    if name in _SECRET_FILES or name.startswith(".env"):
        return True
    return name.endswith(_SECRET_SUFFIXES)


def _write_roots(
    workspace_path: Optional[str], workspace_paths: Optional[list[str]] = None
) -> list[Path]:
    roots = [Path(settings.sandbox_output_path)]
    if workspace_path:
        roots.append(Path(workspace_path))
    for extra in workspace_paths or []:
        if isinstance(extra, str) and extra.strip():
            roots.append(Path(extra))
    return roots


def _resolve_editable(
    path: str, workspace_path: Optional[str], workspace_paths: Optional[list[str]] = None
) -> Path:
    resolved = resolve_safe_path(
        normalize_agent_path(path, workspace_path),
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        must_exist=True,
    )
    if not resolved.is_file():
        raise ApiError(ErrorCode.PARAM_INVALID, "目标是目录或不存在，无法编辑", http_status=400)
    if not is_path_allowed(resolved, _write_roots(workspace_path, workspace_paths)):
        raise PathNotAllowedError(str(path))
    return resolved


def _read_editable_text(resolved: Path) -> tuple[str, bytes]:
    assert_file_type_allowed(resolved, mode="read")
    assert_file_size_allowed(resolved)
    raw = resolved.read_bytes()
    if b"\x00" in raw:
        raise ApiError(ErrorCode.PARAM_INVALID, "目标疑似二进制文件，拒绝文本编辑", http_status=400)
    if resolved.suffix.lower() not in _TEXT_SUFFIXES:
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "目标不是可识别的文本文件（无法 UTF-8 解码）",
                http_status=400,
            ) from exc
    return _decode_text(raw), raw


def _write_text(resolved: Path, text: str) -> tuple[int, str]:
    payload = text.encode("utf-8")
    limit_bytes = settings.file_read_max_mb * 1024 * 1024
    if len(payload) > limit_bytes:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"写入内容超过上限 {settings.file_read_max_mb}MB",
            http_status=413,
        )
    assert_file_type_allowed(resolved, mode="write")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(resolved, payload)
    return len(payload), _sha256_hex(payload)


def _sha256_hex(payload: bytes) -> str:
    import hashlib

    return hashlib.sha256(payload).hexdigest()


def _match_variant(content: str, old: str) -> tuple[str, str]:
    """返回 (实际 old, 换行风格)；优先精确匹配，再兼容 CRLF 差异。"""
    if old in content:
        return old, "\r\n" if "\r\n" in old else "\n"
    if "\n" in old and "\r\n" not in old:
        crlf_old = old.replace("\n", "\r\n")
        if crlf_old in content:
            return crlf_old, "\r\n"
    if "\r\n" in old:
        lf_old = old.replace("\r\n", "\n")
        if lf_old in content:
            return lf_old, "\n"
    return old, "\n"


async def file_edit(
    path: str,
    old_text: str,
    new_text: str = "",
    replace_all: bool = False,
    expected_replacements: Optional[int] = None,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """精确替换文件中的文本；默认唯一命中，歧义时拒绝而不是猜。"""
    start = time.perf_counter()
    assert_tool_invokable("file_edit")
    enforce_rate_limit(agent_id)

    old = str(old_text or "")
    new = str(new_text or "")
    if not old:
        raise ApiError(ErrorCode.PARAM_INVALID, "old_text 不能为空", http_status=400)

    resolved = await asyncio.to_thread(_resolve_editable, path, workspace_path, workspace_paths)
    content, _ = await asyncio.to_thread(_read_editable_text, resolved)
    actual_old, newline = _match_variant(content, old)
    count = content.count(actual_old)
    if count == 0:
        return ToolResult(
            tool="file_edit",
            ok=False,
            message="未找到 old_text；文件未修改（请先读取确认原文与换行）",
            elapsed_ms=_elapsed_ms(start),
        )
    if expected_replacements is not None and count != expected_replacements:
        return ToolResult(
            tool="file_edit",
            ok=False,
            message=f"命中 {count} 处，与 expected_replacements={expected_replacements} 不符；文件未修改",
            elapsed_ms=_elapsed_ms(start),
        )
    if count > 1 and not replace_all:
        return ToolResult(
            tool="file_edit",
            ok=False,
            message=f"命中 {count} 处，存在歧义；文件未修改（缩小上下文或设置 replace_all=true）",
            elapsed_ms=_elapsed_ms(start),
        )

    actual_new = new
    if newline == "\r\n":
        actual_new = new.replace("\r\n", "\n").replace("\n", "\r\n")
    else:
        actual_new = new.replace("\r\n", "\n")
    updated = content.replace(actual_old, actual_new, count if replace_all else 1)
    size, digest = await asyncio.to_thread(_write_text, resolved, updated)
    return ToolResult(
        tool="file_edit",
        ok=True,
        data={
            "path": str(resolved),
            "replacements": count if replace_all else 1,
            "size": size,
            "sha256": digest,
            "newline": "crlf" if newline == "\r\n" else "lf",
        },
        message=f"已精确替换 {count if replace_all else 1} 处",
        elapsed_ms=_elapsed_ms(start),
    )


_HUNK_RE = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")


class PatchError(ValueError):
    """unified diff 无法安全应用。"""


def _parse_hunks(patch: str) -> list[dict[str, Any]]:
    lines = patch.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    hunks: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None
    for raw in lines:
        if raw.startswith("--- ") or raw.startswith("+++ "):
            continue
        match = _HUNK_RE.match(raw)
        if match:
            if current is not None:
                hunks.append(current)
            old_start = int(match.group(1))
            old_count = int(match.group(2)) if match.group(2) is not None else 1
            new_start = int(match.group(3))
            new_count = int(match.group(4)) if match.group(4) is not None else 1
            current = {
                "old_start": old_start,
                "old_count": old_count,
                "new_start": new_start,
                "new_count": new_count,
                "old": [],
                "new": [],
            }
            continue
        if current is None:
            continue
        if raw.startswith("\\"):
            continue
        if raw == "":
            continue
        if raw.startswith("+"):
            current["new"].append(raw[1:])
        elif raw.startswith("-"):
            current["old"].append(raw[1:])
        else:
            value = raw[1:] if raw.startswith(" ") else raw
            current["old"].append(value)
            current["new"].append(value)
    if current is not None:
        hunks.append(current)
    if not hunks:
        raise PatchError("补丁中没有可应用的 @@ hunk")
    return hunks


def _apply_patch_text(original: str, patch: str) -> tuple[str, int]:
    newline = "\r\n" if "\r\n" in original else "\n"
    normalized = original.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    hunks = _parse_hunks(patch)
    patched = list(lines)
    for hunk in sorted(hunks, key=lambda item: item["old_start"], reverse=True):
        old_start = int(hunk["old_start"])
        old_count = int(hunk["old_count"])
        index = old_start if old_count == 0 else max(0, old_start - 1)
        old = list(hunk["old"])
        new = list(hunk["new"])
        if old_count and len(old) != old_count:
            raise PatchError(
                f"hunk @@ -{old_start},{old_count} 的旧行数为 {len(old)}，与头声明不符"
            )
        actual = patched[index:index + len(old)]
        if actual != old:
            raise PatchError(
                f"hunk @@ -{old_start},{old_count} 上下文不匹配；文件未修改"
            )
        patched[index:index + len(old)] = new
    result = "\n".join(patched)
    if original.endswith(("\n", "\r")) and not result.endswith("\n"):
        result += "\n"
    if newline == "\r\n":
        result = result.replace("\n", "\r\n")
    return result, len(hunks)


async def apply_patch(
    path: str,
    patch: str,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """应用 unified diff；任一 hunk 不匹配即整体拒绝，不做部分写入。"""
    start = time.perf_counter()
    assert_tool_invokable("apply_patch")
    enforce_rate_limit(agent_id)

    if not str(patch or "").strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "patch 不能为空", http_status=400)

    resolved = await asyncio.to_thread(_resolve_editable, path, workspace_path, workspace_paths)
    for raw_line in str(patch).splitlines():
        if raw_line.startswith("+++ "):
            header_path = raw_line[4:].split("	", 1)[0].strip()
            if header_path == "/dev/null":
                return ToolResult(
                    tool="apply_patch",
                    ok=False,
                    message="不支持删除文件的补丁（+++ /dev/null）",
                    elapsed_ms=_elapsed_ms(start),
                )
            if header_path and Path(header_path).name != resolved.name:
                return ToolResult(
                    tool="apply_patch",
                    ok=False,
                    message=f"补丁目标文件名 {Path(header_path).name} 与 path 不一致；文件未修改",
                    elapsed_ms=_elapsed_ms(start),
                )
    content, _ = await asyncio.to_thread(_read_editable_text, resolved)
    try:
        updated, hunks = await asyncio.to_thread(_apply_patch_text, content, patch)
    except PatchError as exc:
        return ToolResult(
            tool="apply_patch",
            ok=False,
            message=str(exc),
            elapsed_ms=_elapsed_ms(start),
        )

    size, digest = await asyncio.to_thread(_write_text, resolved, updated)
    return ToolResult(
        tool="apply_patch",
        ok=True,
        data={
            "path": str(resolved),
            "hunks": hunks,
            "size": size,
            "sha256": digest,
        },
        message=f"已应用 {hunks} 个 hunk",
        elapsed_ms=_elapsed_ms(start),
    )


def _iter_search_files(
    root: Path, workspace_path: Optional[str], workspace_paths: Optional[list[str]] = None
) -> Iterable[Path]:
    if root.is_file():
        if not _is_secret_file(root):
            yield root
        return
    scanned = 0
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            name for name in dirs
            if name not in _SKIP_DIRS and not os.path.islink(os.path.join(current, name))
        )
        for name in sorted(files):
            if scanned >= _SEARCH_MAX_FILES:
                return
            candidate = Path(current) / name
            if candidate.is_symlink() or _is_secret_file(candidate):
                continue
            try:
                if candidate.stat().st_size > _SEARCH_MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            try:
                resolved = resolve_safe_path(
                    candidate, workspace_path=workspace_path, workspace_paths=workspace_paths
                )
            except PathNotAllowedError:
                continue
            scanned += 1
            yield resolved


def _match_glob(relative: str, name: str, patterns: list[str]) -> bool:
    if not patterns:
        return True
    return any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(relative, pat) for pat in patterns)


def _read_search_text(path: Path) -> Optional[str]:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in raw:
        return None
    return _decode_text(raw)


def _search_sync(
    root: Path,
    *,
    workspace_path: Optional[str],
    workspace_paths: Optional[list[str]] = None,
    matcher: re.Pattern[str],
    glob_patterns: list[str],
    max_results: int,
    context_lines: int,
) -> tuple[list[dict[str, Any]], int, bool]:
    matches: list[dict[str, Any]] = []
    scanned = 0
    truncated = False
    for path in _iter_search_files(root, workspace_path, workspace_paths):
        text = _read_search_text(path)
        if text is None:
            continue
        scanned += 1
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            relative = path.name
        if not _match_glob(relative, path.name, glob_patterns):
            continue
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for index, line in enumerate(lines):
            for hit in matcher.finditer(line):
                before = lines[max(0, index - context_lines):index]
                after = lines[index + 1:index + 1 + context_lines]
                matches.append(
                    {
                        "path": str(path),
                        "relative_path": relative,
                        "line": index + 1,
                        "column": hit.start() + 1,
                        "match": hit.group(0)[:200],
                        "preview": line.strip()[:_PREVIEW_MAX_CHARS],
                        "context": before + after if context_lines else [],
                    }
                )
                if len(matches) >= max_results:
                    return matches, scanned, True
    return matches, scanned, truncated


# ---------------------------------------------------------------------------
# 可选 ripgrep 后端（literal / 递归 / 无 context_lines 时启用）
# ---------------------------------------------------------------------------

_GREP_BACKEND_ENV = "VERBOT_GREP_BACKEND"


def _grep_backend() -> str:
    """auto（默认，rg 可用即用）/ rg（强制，缺失时回退）/ python。"""
    return str(os.getenv(_GREP_BACKEND_ENV, "auto")).strip().lower() or "auto"


def _rg_binary() -> Optional[str]:
    return shutil.which("rg")


def _search_order_key(relative: str) -> tuple[tuple[int, str], ...]:
    """复刻 ``_iter_search_files`` 的 DFS 顺序：同目录文件先于子目录，均按名字排序。"""
    parts = relative.split("/")
    return tuple([(1, part) for part in parts[:-1]] + [(0, parts[-1])])


def _rg_exclude_globs() -> list[str]:
    """把 skip 目录与密钥文件映射为 rg glob（防 rg 读取敏感内容）；Post-filter 仍会再校验。"""
    globs = [f"!**/{name}/**" for name in sorted(_SKIP_DIRS)]
    globs.append("!**/.env*")
    globs.extend(f"!**/{name}" for name in sorted(_SECRET_FILES))
    globs.extend(f"!**/*{suffix}" for suffix in _SECRET_SUFFIXES)
    return globs


def _search_rg(
    root: Path,
    *,
    pattern: str,
    glob_patterns: list[str],
    max_results: int,
    case_sensitive: bool,
) -> Optional[tuple[list[dict[str, Any]], int, bool]]:
    """用 ripgrep 执行 literal 检索；不可用/执行失败返回 ``None``（调用方回退 Python）。"""
    binary = _rg_binary()
    if binary is None:
        return None
    command = [
        binary,
        "--json",
        "--stats",
        "--no-ignore",
        "--hidden",
        "--no-messages",
        "--max-filesize",
        str(_SEARCH_MAX_FILE_BYTES),
    ]
    for item in _rg_exclude_globs():
        command.extend(["--glob", item])
    command.append("--case-sensitive" if case_sensitive else "--ignore-case")
    command.extend(["-F", "--", pattern, str(root)])
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            # rg 固定输出 UTF-8；Windows 中文环境默认 cp936 会把非 ASCII 路径/行解码坏。
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning("ripgrep 执行失败，回退 Python 检索", exc_info=True)
        return None
    if completed.returncode not in (0, 1):
        logger.warning("ripgrep 退出码 %s，回退 Python 检索", completed.returncode)
        return None

    collected: list[tuple[tuple[tuple[int, str], ...], int, int, dict[str, Any]]] = []
    scanned = 0
    cap = max_results * 100
    for raw in completed.stdout.splitlines():
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        event_type = event.get("type")
        if event_type == "summary":
            stats = (event.get("data") or {}).get("stats") or {}
            # 注意：rg 的 stats.searches 只统计「产生搜索事件的文件」（即命中文件），
            # 与 Python 的 scanned_files（实际读取文件数）口径不同；此处如实返回，
            # 不额外做一次全量 --files 扫描来凑数。
            scanned = int(stats.get("searches") or 0)
            continue
        if event_type != "match":
            continue
        data = event.get("data") or {}
        path_text = (data.get("path") or {}).get("text") or ""
        line_number = int(data.get("line_number") or 0)
        line_text = (data.get("lines") or {}).get("text") or ""
        if not path_text:
            continue
        try:
            relative = Path(path_text).resolve().relative_to(root).as_posix()
        except ValueError:
            relative = Path(path_text).name
        if any(part in _SKIP_DIRS for part in relative.split("/")[:-1]):
            continue
        if _is_secret_file(Path(relative)):
            continue
        name = relative.rsplit("/", 1)[-1]
        if not _match_glob(relative, name, glob_patterns):
            continue
        line_bytes = line_text.encode("utf-8")
        preview = line_text.strip()[:_PREVIEW_MAX_CHARS]
        for submatch in data.get("submatches") or []:
            start = int(submatch.get("start") or 0)
            end = int(submatch.get("end") or 0)
            # rg 的 start/end 是 UTF-8 字节偏移；Python 语义是字符列，需换算。
            column = len(line_bytes[:start].decode("utf-8", errors="replace")) + 1
            entry = {
                "path": str(root / relative) if relative != Path(path_text).name else path_text,
                "relative_path": relative,
                "line": line_number,
                "column": column,
                "match": line_bytes[start:end].decode("utf-8", errors="replace")[:200],
                "preview": preview,
                "context": [],
            }
            collected.append(
                (_search_order_key(relative), line_number, column, entry)
            )
            if len(collected) > cap:
                break
        if len(collected) > cap:
            break

    collected.sort(key=lambda item: (item[0], item[1], item[2]))
    limited = [item[3] for item in collected[:max_results]]
    # 与 Python 侧一致：命中数达到上限即视为截断（即使恰好等于）。
    return limited, scanned, len(collected) >= max_results


async def grep(
    path: str,
    pattern: str,
    glob: str = "",
    recursive: bool = True,
    case_sensitive: bool = True,
    regex: bool = True,
    max_results: int = 100,
    context_lines: int = 0,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """按内容/正则检索工作区文本；返回文件、行、列与预览。"""
    start = time.perf_counter()
    assert_tool_invokable("grep")
    enforce_rate_limit(agent_id)

    if not str(pattern or ""):
        raise ApiError(ErrorCode.PARAM_INVALID, "pattern 不能为空", http_status=400)
    root = await asyncio.to_thread(
        resolve_safe_path,
        normalize_agent_path(path, workspace_path),
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        must_exist=True,
    )
    if not recursive and root.is_dir():
        files = [
            item for item in root.iterdir()
            if item.is_file() and not _is_secret_file(item)
        ]
        # 非递归时用一个临时根：逐文件交给同一匹配内核
        matches: list[dict[str, Any]] = []
        scanned = 0
        limit = max(1, min(int(max_results or 100), _SEARCH_MAX_RESULTS))
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            matcher = re.compile(pattern if regex else re.escape(pattern), flags)
        except re.error as exc:
            raise ApiError(ErrorCode.PARAM_INVALID, f"正则无效：{exc}", http_status=400) from exc
        patterns = [part.strip() for part in str(glob or "").split(",") if part.strip()]
        for item in files:
            if not _match_glob(item.name, item.name, patterns):
                continue
            text = await asyncio.to_thread(_read_search_text, item)
            if text is None:
                continue
            scanned += 1
            lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            for index, line in enumerate(lines):
                for hit in matcher.finditer(line):
                    matches.append(
                        {
                            "path": str(item),
                            "relative_path": item.name,
                            "line": index + 1,
                            "column": hit.start() + 1,
                            "match": hit.group(0)[:200],
                            "preview": line.strip()[:_PREVIEW_MAX_CHARS],
                            "context": [],
                        }
                    )
                    if len(matches) >= limit:
                        return ToolResult(
                            tool="grep",
                            ok=True,
                            data={"matches": matches, "scanned_files": scanned},
                            message=f"匹配 {len(matches)} 处（已截断）",
                            truncated=True,
                            elapsed_ms=_elapsed_ms(start),
                        )
        return ToolResult(
            tool="grep",
            ok=True,
            data={"matches": matches, "scanned_files": scanned},
            message=f"匹配 {len(matches)} 处",
            elapsed_ms=_elapsed_ms(start),
        )

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        matcher = re.compile(pattern if regex else re.escape(pattern), flags)
    except re.error as exc:
        raise ApiError(ErrorCode.PARAM_INVALID, f"正则无效：{exc}", http_status=400) from exc
    patterns = [part.strip() for part in str(glob or "").split(",") if part.strip()]
    limit = max(1, min(int(max_results or 100), _SEARCH_MAX_RESULTS))
    context = max(0, min(int(context_lines or 0), 3))
    if _grep_backend() in ("auto", "rg") and not regex and context == 0:
        try:
            rg_result = await asyncio.to_thread(
                _search_rg,
                root,
                pattern=pattern,
                glob_patterns=patterns,
                max_results=limit,
                case_sensitive=case_sensitive,
            )
        except Exception:  # noqa: BLE001 - rg 后端异常一律回退，不影响检索可用性
            logger.warning("ripgrep 后端异常，回退 Python 检索", exc_info=True)
            rg_result = None
        if rg_result is not None:
            matches, scanned, truncated = rg_result
            return ToolResult(
                tool="grep",
                ok=True,
                data={"matches": matches, "scanned_files": scanned},
                message=f"匹配 {len(matches)} 处" + ("（已截断）" if truncated else ""),
                truncated=truncated,
                elapsed_ms=_elapsed_ms(start),
            )
    matches, scanned, truncated = await asyncio.to_thread(
        _search_sync,
        root,
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        matcher=matcher,
        glob_patterns=patterns,
        max_results=limit,
        context_lines=context,
    )
    return ToolResult(
        tool="grep",
        ok=True,
        data={"matches": matches, "scanned_files": scanned},
        message=f"匹配 {len(matches)} 处" + ("（已截断）" if truncated else ""),
        truncated=truncated,
        elapsed_ms=_elapsed_ms(start),
    )


_CODE_GLOBS = {
    "python": "*.py,*.pyi",
    "javascript": "*.js,*.jsx,*.mjs,*.cjs",
    "typescript": "*.ts,*.tsx",
    "vue": "*.vue",
    "java": "*.java",
    "go": "*.go",
    "rust": "*.rs",
    "csharp": "*.cs",
    "php": "*.php",
    "ruby": "*.rb",
    "sql": "*.sql",
}

_DEFINITION_RE = re.compile(
    r"(?i)^\s*(?:export\s+)?(?:async\s+)?(?:def|class|interface|type|enum|struct|function|"
    r"const|let|var|public|private|protected|internal|static|final|abstract|override)\b|"
    r"\b(?:def|class|interface|struct|function)\s+"
)


async def code_search(
    query: str,
    path: str,
    language: str = "",
    max_results: int = 100,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """按符号检索定义/引用；返回结构化命中并标记疑似定义行。"""
    start = time.perf_counter()
    assert_tool_invokable("code_search")
    enforce_rate_limit(agent_id)

    symbol = str(query or "").strip()
    if not symbol:
        raise ApiError(ErrorCode.PARAM_INVALID, "query 不能为空", http_status=400)
    root = await asyncio.to_thread(
        resolve_safe_path,
        normalize_agent_path(path, workspace_path),
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        must_exist=True,
    )
    pattern = rf"(?<![A-Za-z0-9_]){re.escape(symbol)}(?![A-Za-z0-9_])"
    matcher = re.compile(pattern)
    globs = _CODE_GLOBS.get(str(language or "").strip().lower(), "")
    glob_patterns = [part.strip() for part in globs.split(",") if part.strip()]
    limit = max(1, min(int(max_results or 100), _SEARCH_MAX_RESULTS))
    matches, scanned, truncated = await asyncio.to_thread(
        _search_sync,
        root,
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        matcher=matcher,
        glob_patterns=glob_patterns,
        max_results=limit,
        context_lines=0,
    )
    for item in matches:
        item["is_definition"] = bool(_DEFINITION_RE.search(item["preview"]))
    definitions = [item for item in matches if item["is_definition"]]
    references = [item for item in matches if not item["is_definition"]]
    return ToolResult(
        tool="code_search",
        ok=True,
        data={
            "query": symbol,
            "definitions": definitions,
            "references": references,
            "scanned_files": scanned,
        },
        message=f"找到 {len(definitions)} 处定义、{len(references)} 处引用"
        + ("（已截断）" if truncated else ""),
        truncated=truncated,
        elapsed_ms=_elapsed_ms(start),
    )


__all__ = ["apply_patch", "code_search", "file_edit", "grep"]