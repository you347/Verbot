"""本文件用途
------------
P1 文件类工具执行层：``file_search`` / ``file_read`` / ``file_write`` 的真实实现。

依据契约
--------
- ``doc/电子规划/p1/P1落地设计.md`` §四 / §4.1 / §4.2 / §4.3（逐工具规格与安全约束）
- ``doc/安全沙箱设计.md`` §3.1（三处白名单根）/ §3.2（路径校验不得退化）/ §3.3
- ``doc/架构决策记录.md`` D16（产出落盘 output/）/ D28（100MB 上限、不支持视频）
- ``app/safety/sandbox_guard.py``：``resolve_safe_path`` / ``is_path_allowed`` /
  ``assert_file_type_allowed`` / ``assert_file_size_allowed``（复用，不另写一套）

安全约定
--------
1. 每个 handler 入口先过工具门禁（``assert_tool_invokable``），涉及路径先 ``resolve_safe_path``，
   再做实际 IO。失败抛 ``ApiError`` 子类，不吞异常、不返回假成功。
2. ``file_write`` 的根**严格限定在 ``settings.sandbox_output_path``**，不得写 workspace。
3. 文本类超过 ``file_read_max_chars`` 必须截断并置 ``truncated=True``（禁止静默截断）。
4. 落库 ``outputs`` 表由 ``services/java_callback.py``（AG-PY-STATE / T7）负责，本层只在
   ``ToolResult.data`` 返回足够信息，**不调用 java_callback**。
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from app.context.security import is_sensitive_relpath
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

logger = logging.getLogger(__name__)

#: file_search 结果上限（P1落地设计 §4.1）
FILE_SEARCH_MAX_RESULTS = 50

#: P1 支持解析的文档/表格格式
_PDF_EXTS = frozenset({".pdf"})
_DOCX_EXTS = frozenset({".docx"})
_XLSX_EXTS = frozenset({".xlsx"})
_TEXT_EXTS = frozenset(
    {
        ".txt",
        ".md",
        ".csv",
        ".json",
        ".html",
        ".htm",
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".vue",
        ".java",
        ".go",
        ".rs",
        ".c",
        ".h",
        ".cpp",
        ".hpp",
        ".css",
        ".scss",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".xml",
        ".sql",
        ".sh",
    }
)

#: 旧格式：需 LibreOffice 转换，P1 不做（P1落地设计 §4.2）
_LEGACY_OFFICE_EXTS = frozenset({".doc", ".xls"})
#: 视频：D28 明确不进沙箱
_VIDEO_EXTS = frozenset({".mp4", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".webm", ".m4v", ".mpg", ".mpeg"})

_SUPPORTED_DESC = (
    "PDF / DOCX / XLSX 及纯文本类文件（TXT / MD / CSV / JSON / HTML / 常见代码与配置文本，"
    "如 .py/.js/.ts/.vue/.java/.go/.rs/.prisma/.graphql/.proto 等）"
)

#: 未知/无扩展名文件的文本嗅探窗口（字节）：用于支持 .prisma、Dockerfile、Makefile 等
#: 未逐一枚举的源码/配置文本；二进制（含 NUL 或控制字符比例过高）仍拒绝。
_TEXT_SNIFF_BYTES = 8192


def _looks_like_text(path: Path) -> bool:
    """保守嗅探：文件头部无 NUL 且控制字符比例极低才视为纯文本。"""
    try:
        with path.open("rb") as handle:
            sample = handle.read(_TEXT_SNIFF_BYTES)
    except OSError:
        return False
    if not sample:
        return True
    if b"\x00" in sample:
        return False
    # 允许常见空白控制符（\t \n \r \f \b），其余控制字节超过 2% 视为二进制
    allowed = {8, 9, 10, 12, 13}
    control = sum(1 for byte in sample if byte < 32 and byte not in allowed)
    return (control / len(sample)) <= 0.02


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _fsync_directory(directory: Path) -> None:
    """目录 fsync（尽力而为）：Windows 不支持打开目录句柄，直接跳过。"""
    if os.name == "nt":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


@contextmanager
def _exclusive_file_lock(handle: Any) -> Iterator[None]:
    """跨平台独占文件锁（追加写串行化）。

    - Windows：``msvcrt.locking`` 锁定首字节；冲突重试后失败 → 409 明确报错；
    - POSIX：``fcntl.flock(LOCK_EX)``。

    锁只保护本次写过程；进程异常退出时由操作系统释放。
    """
    if os.name == "nt":
        import msvcrt  # noqa: WPS433

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        except OSError as exc:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "目标文件正被其他写入占用，请稍后重试",
                http_status=409,
            ) from exc
        try:
            yield
        finally:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        return

    import fcntl  # noqa: WPS433

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    except OSError as exc:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "目标文件正被其他写入占用，请稍后重试",
            http_status=409,
        ) from exc
    try:
        yield
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass


def _atomic_write(resolved: Path, payload: bytes) -> None:
    """同目录临时文件 → flush/fsync → ``os.replace`` → 目录 fsync（尽力）。

    中断/异常时清理临时文件，目标文件要么是旧完整版本，要么是新完整版本。
    """
    tmp = resolved.with_name(f".{resolved.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, resolved)
        _fsync_directory(resolved.parent)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _append_with_lock(resolved: Path, payload: bytes) -> None:
    """追加写：持有独占锁后写入并 flush/fsync，锁冲突明确报错。"""
    with resolved.open("ab") as handle:
        with _exclusive_file_lock(handle):
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())


def _entry(path: Path) -> dict[str, Any]:
    try:
        stat = path.stat()
        size = stat.st_size
        modified_at = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
    except OSError:
        size = 0
        modified_at = ""
    return {
        "path": str(path),
        "name": path.name,
        "size": size,
        "modified_at": modified_at,
        "is_dir": path.is_dir(),
    }


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_pdf(path: Path, page: Optional[int]) -> tuple[str, Optional[int]]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    page_count = len(reader.pages)
    if page is not None:
        if page < 1 or page > page_count:
            raise ApiError(ErrorCode.PARAM_INVALID, f"页码超出范围（共 {page_count} 页）", http_status=400)
        return (reader.pages[page - 1].extract_text() or ""), page_count
    parts = [(p.extract_text() or "") for p in reader.pages]
    return "\n".join(parts), page_count


def _read_docx(path: Path) -> str:
    import docx  # python-docx，导入名为 docx

    document = docx.Document(str(path))
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(lines)


def _read_xlsx(path: Path) -> str:
    import openpyxl

    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for sheet in workbook.worksheets:
            lines.append(f"[{sheet.title}]")
            for row in sheet.iter_rows(values_only=True):
                lines.append("\t".join("" if v is None else str(v) for v in row))
    finally:
        workbook.close()
    return "\n".join(lines)


def _truncate(text: str, message_prefix: str) -> tuple[str, bool, str]:
    limit = settings.file_read_max_chars
    if len(text) <= limit:
        return text, False, ""
    total = len(text)
    message = f"{message_prefix}内容超过 {limit} 字符上限，已在第 {limit} 字符处截断（原文共 {total} 字符）"
    return text[:limit], True, message


def _search_entries(
    root: Path,
    pattern: str,
    recursive: bool,
    workspace_path: Optional[str],
    workspace_paths: Optional[list[str]] = None,
) -> tuple[list[dict[str, Any]], bool]:
    """同步检索（R-01：由 ``asyncio.to_thread`` 执行，避免阻塞事件循环）。"""
    iterator = root.rglob(pattern) if recursive else root.glob(pattern)
    entries: list[dict[str, Any]] = []
    truncated = False
    for item in iterator:
        # 对每个命中项再校验一次路径：白名单内的 junction/符号链接可能指向外部
        try:
            resolved = resolve_safe_path(
                item, workspace_path=workspace_path, workspace_paths=workspace_paths
            )
        except PathNotAllowedError:
            logger.warning("file_search 跳过越界命中：%s", item)
            continue
        entries.append(_entry(resolved))
        if len(entries) > FILE_SEARCH_MAX_RESULTS:
            truncated = True
            break
    entries = entries[:FILE_SEARCH_MAX_RESULTS]
    entries.sort(key=lambda e: e["path"])
    return entries, truncated


def _read_file_content(
    resolved: Path, ext: str, page: Optional[int]
) -> tuple[str, Optional[int]]:
    """按扩展名解析文本（同步 IO；由 handler 卸载到线程池）。"""
    if ext in _PDF_EXTS:
        return _read_pdf(resolved, page)
    if ext in _DOCX_EXTS:
        return _read_docx(resolved), None
    if ext in _XLSX_EXTS:
        return _read_xlsx(resolved), None
    return _decode_text(resolved.read_bytes()), None


def _write_file_payload(resolved: Path, payload: bytes, mode: str) -> int:
    """落盘（同步 IO；由 handler 卸载到线程池），返回最终文件大小。"""
    # 目标已在白名单根（output/ 或当前工作区）内，父目录可创建。
    resolved.parent.mkdir(parents=True, exist_ok=True)
    # V2-A2：覆盖写原子替换；追加写加锁 + fsync。失败不留半文件。
    if mode == "w":
        _atomic_write(resolved, payload)
    else:
        _append_with_lock(resolved, payload)
    return resolved.stat().st_size


async def file_search(
    path: str,
    pattern: str,
    recursive: bool = True,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在检索根内按通配符查找文件，返回匹配项元数据（上限 50 条）。

    LA-13：``workspace_paths``（分组多文件夹）均为可读写白名单根；相对路径优先主文件夹。
    """
    start = time.perf_counter()
    assert_tool_invokable("file_search")
    enforce_rate_limit(agent_id)

    root = resolve_safe_path(
        normalize_agent_path(path, workspace_path),
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        must_exist=True,
    )
    if not root.is_dir():
        raise ApiError(ErrorCode.PARAM_INVALID, "检索根不是目录", http_status=400)

    # R-01：目录遍历/逐项校验是同步 IO，卸载到线程池（签名与返回结构不变）。
    entries, truncated = await asyncio.to_thread(
        _search_entries, root, pattern, recursive, workspace_path, workspace_paths
    )

    message = f"共匹配 {len(entries)} 项" + ("（已截断至上限 50 条）" if truncated else "")
    return ToolResult(
        tool="file_search",
        ok=True,
        data=entries,
        message=message,
        truncated=truncated,
        elapsed_ms=_elapsed_ms(start),
    )


def _assert_not_sensitive_file(resolved: Path) -> None:
    """安全修复 #4：工具层敏感文件兜底（不依赖可关闭/可 shadow 的 AG 权限策略）。

    与 ``context/index.py``、``context/rules.py``、``code_tools`` 共用同一套判定：
    ``.env*`` / ``credentials*`` / ``secrets*`` / ``*.pem|*.key|*.p12|*.jks|*.sqlite|*.db`` /
    ``.ssh`` 目录一律拒绝读写。
    """
    if is_sensitive_relpath(resolved.name) or is_sensitive_relpath(str(resolved)):
        logger.warning("拒绝访问敏感文件：%s", resolved.name)
        raise ApiError(ErrorCode.FORBIDDEN, "拒绝访问敏感文件", http_status=403)


async def file_read(
    path: str,
    page: Optional[int] = None,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """读取白名单内文件并按扩展名分派解析器，返回抽取文本。"""
    start = time.perf_counter()
    assert_tool_invokable("file_read")
    enforce_rate_limit(agent_id)

    resolved = resolve_safe_path(
        normalize_agent_path(path, workspace_path),
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        must_exist=True,
    )
    if resolved.is_dir():
        raise ApiError(ErrorCode.PARAM_INVALID, "目标是目录，无法读取", http_status=400)
    _assert_not_sensitive_file(resolved)

    # 类型黑名单 → 大小上限（先判大小再读，防大文件打爆内存）
    assert_file_type_allowed(resolved, mode="read")
    assert_file_size_allowed(resolved)

    ext = resolved.suffix.lower()

    if ext in _VIDEO_EXTS:
        return ToolResult(
            tool="file_read",
            ok=False,
            message=f"不支持视频文件（{ext}）：按 D28 视频不进沙箱",
            elapsed_ms=_elapsed_ms(start),
        )
    if ext in _LEGACY_OFFICE_EXTS:
        return ToolResult(
            tool="file_read",
            ok=False,
            message=f"不支持的格式（{ext}）：旧版 Office 需 LibreOffice 转换，P1 不做，请转存为 {_SUPPORTED_DESC}",
            elapsed_ms=_elapsed_ms(start),
        )

    page_count: Optional[int] = None
    known_text_ok = ext in _PDF_EXTS or ext in _DOCX_EXTS or ext in _XLSX_EXTS or ext in _TEXT_EXTS
    # 2026-12-22：.prisma / Dockerfile / Makefile 等未逐一枚举的纯文本源码与配置；
    # 仍受路径白名单、敏感文件拦截、类型黑名单、大小上限与文本嗅探共同约束。
    if not known_text_ok:
        known_text_ok = await asyncio.to_thread(_looks_like_text, resolved)
    if known_text_ok:
        # R-01：解析/读盘是同步 IO，卸载到线程池；异常仍按原语义向上抛。
        content, page_count = await asyncio.to_thread(_read_file_content, resolved, ext, page)
    else:
        return ToolResult(
            tool="file_read",
            ok=False,
            message=f"不支持的格式（{ext or '无扩展名'}）：非文本/二进制文件不读取；支持 {_SUPPORTED_DESC}",
            elapsed_ms=_elapsed_ms(start),
        )

    content, truncated, message = _truncate(content, "")
    data: dict[str, Any] = {
        "path": str(resolved),
        "ext": ext,
        "content": content,
        "char_count": len(content),
    }
    if page_count is not None:
        data["page_count"] = page_count
    if not message:
        message = f"读取成功，共 {len(content)} 字符"
    return ToolResult(
        tool="file_read",
        ok=True,
        data=data,
        message=message,
        truncated=truncated,
        elapsed_ms=_elapsed_ms(start),
    )


async def file_write(
    path: str,
    content: str,
    mode: str = "w",
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """把文本写入白名单路径（产出目录 output/ 或工作区/关联文件夹），返回路径与字节数。

    LA-13：``workspace_paths``（分组多文件夹）均可写；相对路径未显式指定时默认落主文件夹，
    绝对路径落在任一关联文件夹内均允许；output/ 仍为独立可写根。
    """
    start = time.perf_counter()
    assert_tool_invokable("file_write")
    enforce_rate_limit(agent_id)

    if mode not in ("w", "a"):
        raise ApiError(ErrorCode.PARAM_INVALID, "mode 只支持 'w' 或 'a'", http_status=400)

    # 通用白名单（含 workspace / workspace_paths），再叠加"仅产出目录或工作区"的限定
    resolved = resolve_safe_path(
        normalize_agent_path(path, workspace_path),
        workspace_path=workspace_path,
        workspace_paths=workspace_paths,
        must_exist=False,
    )
    allowed_roots = [settings.sandbox_output_path]
    if workspace_path:
        allowed_roots.append(Path(workspace_path))
    for extra in workspace_paths or []:
        if isinstance(extra, str) and extra.strip():
            allowed_roots.append(Path(extra))
    if not is_path_allowed(resolved, allowed_roots):
        logger.warning("file_write 拒绝写入允许目录之外的路径：%s", path)
        raise PathNotAllowedError(str(path))

    # 安全修复 #4：敏感文件名同样禁止覆盖/追加（与 file_read 同一兜底）
    _assert_not_sensitive_file(resolved)
    assert_file_type_allowed(resolved, mode="write")

    payload = content.encode("utf-8")
    limit_bytes = settings.file_read_max_mb * 1024 * 1024
    if len(payload) > limit_bytes:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"写入内容超过上限 {settings.file_read_max_mb}MB",
            http_status=413,
        )

    # 目标已在白名单根（output/ 或当前工作区）内，父目录可创建；R-01：落盘卸载到线程池。
    size = await asyncio.to_thread(_write_file_payload, resolved, payload, mode)
    # 落库 outputs 表由 services/java_callback.py 负责（T7 接手），此处仅返回落库所需信息
    return ToolResult(
        tool="file_write",
        ok=True,
        data={"path": str(resolved), "size": size, "bytes_written": len(payload), "mode": mode},
        message=f"写入成功，{len(payload)} 字节",
        elapsed_ms=_elapsed_ms(start),
    )


__all__ = ["FILE_SEARCH_MAX_RESULTS", "file_read", "file_search", "file_write"]