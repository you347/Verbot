"""本文件用途：写后校验的只读探针（真实 IO，可注入 fake 单测）。

边界
----
- 只读：不重写文件、不重复写外部服务；失败/超时一律 ``ProbeResult(False)`` 或抛异常，
  由 ``verify.verify_side_effect_async`` 保守判 unverified；
- 证据只放短字段（路径、大小、字符数、sha256 前缀、任务/习惯 ID），不放正文/密钥；
- Kwey/DayMind 探针复用各自工具模块的 HTTP 客户端（本机服务），单测 monkeypatch
  ``_call_kwey`` / ``_request`` 注入 fake，不读 token、不连真实服务。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from app.core.config import settings
from app.core.verify import ProbeResult


def _probe_at() -> str:
    """证据时间戳（UTC，秒级）；不写本地时区/主机名。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _short_hash(data: bytes) -> str:
    """短哈希（sha256 前 16 hex）；全量哈希无必要且会放大证据体积。"""
    return hashlib.sha256(data).hexdigest()[:16]


def _hash_file(path: Path) -> str:
    """流式读取文件算短哈希；大文件不整份载入内存。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def _as_list(value: Any) -> list[Any]:
    """模型可能把数组序列化成 JSON 字符串；两种形态都接受，其余按空列表处理。"""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _mapping_list(value: Any) -> list[Mapping[str, Any]]:
    return [item for item in _as_list(value) if isinstance(item, Mapping)]


def _int_or_none(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


# ---------------------------------------------------------------------------
# 文件写入回读（同步；本机文件系统）
# ---------------------------------------------------------------------------


def probe_file_write(
    path_value: str,
    content: str,
    mode: str,
    expected_size: Optional[int] = None,
) -> ProbeResult:
    """只读回读：存在性 → 大小 → (mode=w) 内容一致；mode=a 只校验大小。"""
    path = Path(path_value)
    if not path.is_file():
        return ProbeResult(
            False,
            {"path": str(path), "exists": False, "probe_at": _probe_at()},
            "回读失败：文件不存在",
        )

    actual_size = path.stat().st_size
    evidence: dict[str, Any] = {
        "path": str(path),
        "format": path.suffix.lower().lstrip(".") or "unknown",
        "expected_size": expected_size,
        "actual_size": actual_size,
        "size": actual_size,
        "mode": mode,
        "probe_at": _probe_at(),
    }
    if expected_size is not None and actual_size != expected_size:
        return ProbeResult(False, evidence, f"回读大小不一致（{actual_size} != {expected_size}）")

    if mode == "w":
        expected = content.encode("utf-8")
        actual = path.read_bytes()
        if actual != expected:
            return ProbeResult(False, evidence, "回读内容与写入内容不一致")
        evidence["sha256_prefix"] = hashlib.sha256(actual).hexdigest()[:16]
        evidence["hash"] = evidence["sha256_prefix"]
    elif mode == "a":
        # 追加模式没有写入前内容基线，只校验存在与回报大小；不猜内容
        evidence["append_checked"] = "size_only"
    else:
        return ProbeResult(False, evidence, f"未知写入模式：{mode}")

    return ProbeResult(True, evidence, "回读一致")


def probe_file_sha256(
    path_value: str,
    expected_sha256: str,
    expected_size: Optional[int] = None,
) -> ProbeResult:
    """写后只读回读：文件存在、大小一致、sha256 与工具回报一致。"""
    path = Path(path_value)
    if not path.is_file():
        return ProbeResult(
            False,
            {"path": str(path), "exists": False, "probe_at": _probe_at()},
            "回读失败：文件不存在",
        )
    actual_size = path.stat().st_size
    actual_hash = _hash_file(path)
    expected = str(expected_sha256 or "").strip().lower()
    evidence: dict[str, Any] = {
        "path": str(path),
        "size": actual_size,
        "expected_size": expected_size,
        "sha256_prefix": actual_hash,
        "probe_at": _probe_at(),
    }
    if expected_size is not None and actual_size != expected_size:
        return ProbeResult(False, evidence, f"回读大小不一致（{actual_size} != {expected_size}）")
    if not expected or not actual_hash.startswith(expected[:16]):
        return ProbeResult(False, evidence, "回读内容哈希与写入结果不一致")
    return ProbeResult(True, evidence, "回读一致")


# ---------------------------------------------------------------------------
# Kwey 笔记回读（异步；本机 127.0.0.1:17630）
# ---------------------------------------------------------------------------


async def probe_kwey_note(path: str, expected_text: str, *, mode: str) -> ProbeResult:
    """通过 ``kwey.read`` 只读回读笔记，校验写入/追加内容确实存在。"""
    from app.tools.kwey_tools import _call_kwey

    # Kwey read max_chars 上限 40000；读满上限，避免长笔记截断导致尾部追加内容不在窗口内。
    result = await _call_kwey("kwey_read", {"path": path, "max_chars": 40000})
    if not result.ok:
        return ProbeResult(False, {"path": path}, f"Kwey 回读失败：{result.message}")

    data = result.data if isinstance(result.data, Mapping) else {}
    content = str(data.get("content") or "")
    evidence: dict[str, Any] = {"path": path, "chars": len(content), "mode": mode}
    if expected_text:
        # Kwey 落盘/回读会裁剪结尾换行等首尾空白；按去首尾空白后的正文比对，
        # 避免仅因末尾 "\n" 差异把已写入的笔记判为校验失败。
        expected_norm = expected_text.strip()
        content_norm = content.strip()
        if expected_norm not in content_norm:
            total = int(data.get("total_chars") or 0)
            if total > len(content) and expected_norm:
                # 超长笔记：按尾部偏移再读一次（append 文本在末尾）
                offset = max(0, total - len(expected_norm) - 500)
                tail = await _call_kwey(
                    "kwey_read",
                    {
                        "path": path,
                        "offset": offset,
                        "max_chars": min(40000, len(expected_norm) + 1000),
                    },
                )
                if tail.ok and isinstance(tail.data, Mapping):
                    content = str(tail.data.get("content") or "")
                    content_norm = content.strip()
            if expected_norm not in content_norm:
                reason = (
                    "回读内容未包含追加文本"
                    if mode == "append"
                    else "回读内容与写入内容不一致"
                )
                return ProbeResult(False, evidence, reason)
    evidence["sha256_prefix"] = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    evidence["hash"] = evidence["sha256_prefix"]
    return ProbeResult(True, evidence, "Kwey 回读一致")


# ---------------------------------------------------------------------------
# DayMind 回读（异步；本机服务，GET 只读）
# ---------------------------------------------------------------------------


def _id_set(items: Any) -> set[str]:
    if not isinstance(items, list):
        return set()
    return {str(item.get("id")) for item in items if isinstance(item, Mapping) and item.get("id") is not None}


async def probe_daymind_tasks_created(ids: Sequence[Any]) -> ProbeResult:
    """按创建返回的 ID 回查 GET /api/tasks，确认任务真实存在。"""
    from app.tools.daymind_tools import _request

    tasks = await _request("GET", "/api/tasks") or []
    present = _id_set(tasks)
    missing = [str(task_id) for task_id in ids if str(task_id) not in present]
    evidence: dict[str, Any] = {"ids": [str(i) for i in ids], "present": len(ids) - len(missing)}
    if missing:
        return ProbeResult(False, evidence, f"回查缺失任务：{missing}")
    return ProbeResult(True, evidence, "DayMind 任务回查一致")


async def probe_daymind_task_fields(
    task_id: str, expected: Mapping[str, Any]
) -> ProbeResult:
    """回查 GET /api/tasks，逐字段比对 update 的期望值。"""
    from app.tools.daymind_tools import _request

    tasks = await _request("GET", "/api/tasks") or []
    found = None
    for task in tasks if isinstance(tasks, list) else []:
        if isinstance(task, Mapping) and str(task.get("id")) == str(task_id):
            found = task
            break
    if found is None:
        return ProbeResult(False, {"id": str(task_id)}, "回查失败：任务不存在")

    mismatches: list[str] = []
    for field, want in expected.items():
        actual = found.get(field)
        if str(actual) != str(want):
            mismatches.append(f"{field}:{actual}!={want}")
    evidence = {"id": str(task_id), "fields": list(expected)}
    if mismatches:
        return ProbeResult(False, evidence, "回查字段不一致：" + "、".join(mismatches))
    return ProbeResult(True, evidence, "DayMind 任务回查字段一致")


async def probe_daymind_task_deleted(task_id: str) -> ProbeResult:
    from app.tools.daymind_tools import _request

    tasks = await _request("GET", "/api/tasks") or []
    if str(task_id) in _id_set(tasks):
        return ProbeResult(False, {"id": str(task_id)}, "回查失败：任务仍存在（删除未生效）")
    return ProbeResult(True, {"id": str(task_id)}, "DayMind 任务已不存在")


async def probe_daymind_habit_created(habit_id: Optional[Any], name: str) -> ProbeResult:
    from app.tools.daymind_tools import _request

    habits = await _request("GET", "/api/habits") or []
    for habit in habits if isinstance(habits, list) else []:
        if not isinstance(habit, Mapping):
            continue
        if (habit_id is not None and str(habit.get("id")) == str(habit_id)) or str(habit.get("name", "")).strip() == name.strip():
            return ProbeResult(True, {"id": str(habit.get("id")), "name": habit.get("name")}, "DayMind 习惯回查一致")
    return ProbeResult(False, {"id": str(habit_id), "name": name}, "回查失败：习惯不存在")


async def probe_daymind_habit_checked(habit: str, date: str, checked: bool) -> ProbeResult:
    from app.tools.daymind_tools import _request

    habits = await _request("GET", "/api/habits") or []
    for item in habits if isinstance(habits, list) else []:
        if not isinstance(item, Mapping):
            continue
        if str(item.get("name", "")).strip().lower() != habit.strip().lower():
            continue
        actual = date in (item.get("checks") or [])
        evidence = {"habit": item.get("name"), "date": date, "checked": actual}
        if actual != checked:
            return ProbeResult(False, evidence, f"回查打卡状态不一致（{actual} != {checked}）")
        return ProbeResult(True, evidence, "DayMind 打卡回查一致")
    return ProbeResult(False, {"habit": habit, "date": date}, "回查失败：习惯不存在")


# ---------------------------------------------------------------------------
# Office 写入回读（同步；python-docx / openpyxl 重新打开）
# ---------------------------------------------------------------------------


def _cell_text(value: Any) -> str:
    """docx 表头单元格的文本口径（与 docx_io 写入一致）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    return str(value)


def _docx_header_mismatch(document: Any, blocks: Any) -> Optional[str]:
    tables = [
        block for block in _mapping_list(blocks) if str(block.get("type") or "") == "table"
    ]
    for index, block in enumerate(tables):
        if not block.get("header"):
            continue
        rows = _as_list(block.get("rows"))
        if not rows or not isinstance(rows[0], (list, tuple)):
            continue
        if index >= len(document.tables):
            return f"表头校验失败：回读缺少第 {index + 1} 个表格"
        table = document.tables[index]
        if not table.rows:
            return f"表头校验失败：第 {index + 1} 个表格无行"
        actual = [cell.text for cell in table.rows[0].cells]
        wanted = [_cell_text(value) for value in rows[0]]
        if actual[: len(wanted)] != wanted:
            return f"表头不一致（第 {index + 1} 个表格）"
    return None


def probe_office_docx(
    path_value: str,
    *,
    expected: Optional[Mapping[str, Any]] = None,
    blocks: Any = None,
) -> ProbeResult:
    """重新打开 .docx：存在/可解析/段落数/表数/表头；解析异常交给核心判 unverified。"""
    path = Path(path_value)
    evidence: dict[str, Any] = {
        "path": str(path),
        "format": "docx",
        "probe_at": _probe_at(),
    }
    if not path.is_file():
        evidence["exists"] = False
        return ProbeResult(False, evidence, "回读失败：文件不存在")

    evidence["exists"] = True
    evidence["size"] = path.stat().st_size
    summary = expected if isinstance(expected, Mapping) else {}
    expected_size = _int_or_none(summary.get("size"))
    if expected_size is not None and expected_size != evidence["size"]:
        return ProbeResult(
            False,
            evidence,
            f"回读大小与工具回报不一致（{evidence['size']} != {expected_size}）",
        )

    from docx import Document

    # 故意不捕获解析异常：无法打开 → 核心层保守判 unverified（不当成功）
    document = Document(str(path))
    paragraph_count = len(document.paragraphs)
    table_count = len(document.tables)
    evidence["paragraph_count"] = paragraph_count
    evidence["table_count"] = table_count

    expected_paragraphs = _int_or_none(summary.get("paragraph_count"))
    if expected_paragraphs is not None and expected_paragraphs != paragraph_count:
        return ProbeResult(
            False,
            evidence,
            f"回读段落数不一致（{paragraph_count} != {expected_paragraphs}）",
        )
    expected_tables = _int_or_none(summary.get("table_count"))
    if expected_tables is not None and expected_tables != table_count:
        return ProbeResult(
            False, evidence, f"回读表数不一致（{table_count} != {expected_tables}）"
        )

    mismatch = _docx_header_mismatch(document, blocks)
    evidence["header_checked"] = any(
        block.get("header")
        for block in _mapping_list(blocks)
        if str(block.get("type") or "") == "table"
    )
    if mismatch:
        evidence["header_ok"] = False
        return ProbeResult(False, evidence, mismatch)
    if evidence["header_checked"]:
        evidence["header_ok"] = True
    return ProbeResult(True, evidence, "Office 回读一致（段落/表数/表头）")


def _xlsx_cell_equal(actual: Any, expected: Any) -> bool:
    if expected is None:
        return actual is None
    if isinstance(expected, bool):
        return actual is expected
    if isinstance(expected, (int, float)):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and float(actual) == float(expected)
        )
    return str(actual) == str(expected)


def _xlsx_header_mismatch(workbook: Any, sheet_names: Sequence[str], sheets: Any) -> Optional[str]:
    for index, sheet in enumerate(_mapping_list(sheets)):
        if not sheet.get("header"):
            continue
        rows = _as_list(sheet.get("rows"))
        if not rows or not isinstance(rows[0], (list, tuple)):
            continue
        if index >= len(sheet_names):
            return f"表头校验失败：回读缺少第 {index + 1} 个工作表"
        worksheet = workbook[sheet_names[index]]
        for column, wanted in enumerate(rows[0], start=1):
            cell = worksheet.cell(row=1, column=column)
            if not _xlsx_cell_equal(cell.value, wanted):
                return f"表头不一致（{sheet_names[index]}!R1C{column}）"
            if not bool(getattr(cell.font, "bold", False)):
                return f"表头缺少加粗（{sheet_names[index]}!R1C{column}）"
    return None


def probe_office_xlsx(
    path_value: str,
    *,
    expected: Optional[Mapping[str, Any]] = None,
    sheets: Any = None,
) -> ProbeResult:
    """重新打开 .xlsx：存在/可解析/工作表数/名称/表头；解析异常交给核心判 unverified。"""
    path = Path(path_value)
    evidence: dict[str, Any] = {
        "path": str(path),
        "format": "xlsx",
        "probe_at": _probe_at(),
    }
    if not path.is_file():
        evidence["exists"] = False
        return ProbeResult(False, evidence, "回读失败：文件不存在")

    evidence["exists"] = True
    evidence["size"] = path.stat().st_size
    summary = expected if isinstance(expected, Mapping) else {}
    expected_size = _int_or_none(summary.get("size"))
    if expected_size is not None and expected_size != evidence["size"]:
        return ProbeResult(
            False,
            evidence,
            f"回读大小与工具回报不一致（{evidence['size']} != {expected_size}）",
        )

    from openpyxl import load_workbook

    # 故意不捕获解析异常：无法打开 → 核心层保守判 unverified（不当成功）
    workbook = load_workbook(str(path), read_only=False, data_only=False)
    try:
        sheet_names = [str(name) for name in workbook.sheetnames]
        evidence["sheet_count"] = len(sheet_names)
        evidence["sheets"] = sheet_names

        expected_names = summary.get("sheet_names")
        if isinstance(expected_names, (list, tuple)) and [
            str(name) for name in expected_names
        ] != sheet_names:
            return ProbeResult(False, evidence, "回读工作表顺序/名称与工具回报不一致")
        expected_sheets = _int_or_none(summary.get("sheet_count"))
        if expected_sheets is not None and expected_sheets != len(sheet_names):
            return ProbeResult(
                False,
                evidence,
                f"回读工作表数不一致（{len(sheet_names)} != {expected_sheets}）",
            )

        mismatch = _xlsx_header_mismatch(workbook, sheet_names, sheets)
        evidence["header_checked"] = any(
            sheet.get("header") and _as_list(sheet.get("rows"))
            for sheet in _mapping_list(sheets)
        )
        if mismatch:
            evidence["header_ok"] = False
            return ProbeResult(False, evidence, mismatch)
        if evidence["header_checked"]:
            evidence["header_ok"] = True
        return ProbeResult(True, evidence, "Office 回读一致（工作表/表头）")
    finally:
        workbook.close()


# ---------------------------------------------------------------------------
# exec 声明式交付物（只读检查；不执行命令）
# ---------------------------------------------------------------------------


def _resolve_declared_path(expected_path: str, workspace_path: Optional[str]) -> Path:
    """复用 sandbox_guard 解析声明路径；有工作区时收窄到工作区内。"""
    from app.safety.sandbox_guard import (
        PathNotAllowedError,
        is_path_allowed,
        resolve_safe_path,
    )

    raw = expected_path.strip()
    root: Optional[Path] = None
    if isinstance(workspace_path, str) and workspace_path.strip():
        root = Path(workspace_path).expanduser()

    # exec 在沙箱里看到的 /workspace 与 /output 是容器内挂载点；
    # 探针运行在 Python 进程，必须翻译回任务工作区/产出目录，否则会误判越界。
    if root is not None and (raw == "/workspace" or raw.startswith("/workspace/")):
        raw = str(root / raw[len("/workspace"):].lstrip("/"))
    elif raw == "/output" or raw.startswith("/output/"):
        raw = str(settings.sandbox_output_path / raw[len("/output"):].lstrip("/"))
    elif root is not None and not Path(raw).is_absolute():
        raw = str(root / raw)

    resolved = resolve_safe_path(
        raw, workspace_path=str(root) if root is not None else None, must_exist=False
    )
    allowed = [root, settings.sandbox_output_path] if root is not None else []
    if allowed and not is_path_allowed(resolved, allowed):
        raise PathNotAllowedError(raw)
    return resolved


def probe_exec_deliverable(
    expected_path: Any,
    *,
    workspace_path: Optional[str] = None,
    exit_code: Any = None,
) -> ProbeResult:
    """检查模型声明的交付物是否存在/非空/短哈希；**不执行任何命令**。

    路径必须通过 ``sandbox_guard``：声明了工作区时严格收窄到工作区内；
    未提供工作区时退回默认白名单根（output/temp），越界声明直接 failed。
    """
    from app.safety.sandbox_guard import PathNotAllowedError

    if not isinstance(expected_path, str) or not expected_path.strip():
        return ProbeResult(
            False,
            {"declared": False, "probe_at": _probe_at()},
            "expected_path 必须是非空字符串",
        )

    evidence: dict[str, Any] = {"probe_at": _probe_at()}
    if isinstance(exit_code, int) and not isinstance(exit_code, bool):
        evidence["exit_code"] = exit_code
    try:
        path = _resolve_declared_path(expected_path, workspace_path)
    except PathNotAllowedError:
        evidence["path"] = expected_path.strip()
        evidence["workspace_checked"] = bool(workspace_path)
        return ProbeResult(False, evidence, "expected_path 不在工作区内（已拒绝）")

    evidence["path"] = str(path)
    evidence["format"] = path.suffix.lower().lstrip(".") or "unknown"
    if not path.is_file():
        evidence["exists"] = False
        return ProbeResult(False, evidence, "声明交付物不存在")

    evidence["exists"] = True
    evidence["size"] = path.stat().st_size
    if evidence["size"] <= 0:
        # 0 字节更像失败命令的残留而不是交付物；宁可 failed 也不假 done
        return ProbeResult(False, evidence, "声明交付物为空文件（0 字节）")
    evidence["hash"] = _hash_file(path)
    return ProbeResult(True, evidence, "声明交付物存在（只读检查，未执行命令）")