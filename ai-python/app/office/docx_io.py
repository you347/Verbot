"""docx 读写（python-docx 1.2.0）：结构化 blocks → .docx，带写后回读校验。

blocks 结构（与 ``office_docx_write`` 工具 schema 一致）
------------------------------------------------------
- ``{"type": "heading", "text": "...", "level": 1}``：标题（level 1-3）；
- ``{"type": "paragraph", "text": "..."}``：正文段落；
- ``{"type": "bullet", "text": "..."}`` 或 ``{"type": "bullet", "items": ["a", "b"]}``：列表项；
- ``{"type": "table", "rows": [[...], ...], "header": true}``：表格（header 首行加粗）。

安全/失败口径
------------
- 内容规模有上限（块数/表格行列/单元格数/单段文本），超限抛 ``OfficeLimitError``；
- 写入先落同目录临时文件再原子替换；随后**重新打开**校验段落/表格逐字一致，
  不一致抛 ``OfficeVerificationError``（不伪造成功）；
- 读取前校验 zip 签名与 ``word/document.xml``，损坏文件抛 ``OfficeFormatError``。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docx import Document

from app.office._common import assert_office_archive, staged_path
from app.office.errors import (
    OfficeConflictError,
    OfficeFormatError,
    OfficeLimitError,
    OfficeValidationError,
    OfficeVerificationError,
)

logger = logging.getLogger(__name__)

DOCX_EXTENSION = ".docx"

#: 单次写入的规模上限（防超大入参打爆内存；与 100MB 文件上限互补）
MAX_BLOCKS = 2000
MAX_TABLE_ROWS = 1000
MAX_TABLE_COLS = 50
MAX_TABLE_CELLS = 100_000
MAX_BLOCK_TEXT = 100_000

#: 读取默认上限（工具层可覆盖；``max_chars`` 会取 settings.file_read_max_chars）
DEFAULT_MAX_PARAGRAPHS = 200
DEFAULT_MAX_TABLES = 20
DEFAULT_MAX_TABLE_ROWS = 200
DEFAULT_MAX_CHARS = 20_000


@dataclass(frozen=True)
class DocxWriteSummary:
    """一次 docx 写入 + 回读校验后的结果。"""

    path: str
    size: int
    paragraph_count: int
    table_count: int
    block_count: int
    title: str | None = None
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "paragraph_count": self.paragraph_count,
            "table_count": self.table_count,
            "block_count": self.block_count,
            "title": self.title,
            "verified": self.verified,
        }


@dataclass(frozen=True)
class DocxReadResult:
    """docx 读取摘要（段落/表格结构 + 渲染文本，均受上限约束）。"""

    path: str
    paragraph_count: int
    table_count: int
    paragraphs: list[dict[str, Any]] = field(default_factory=list)
    tables: list[list[list[str]]] = field(default_factory=list)
    content: str = ""
    char_count: int = 0
    truncated: bool = False
    truncation_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "format": "docx",
            "paragraph_count": self.paragraph_count,
            "table_count": self.table_count,
            "paragraphs": self.paragraphs,
            "tables": self.tables,
            "content": self.content,
            "char_count": self.char_count,
            "truncated": self.truncated,
            "truncation_reasons": self.truncation_reasons,
        }


def _block_text(value: Any, where: str, *, required: bool) -> str:
    """块文本：字符串原样；数字转字符串；其余类型拒绝。"""
    if value is None:
        if required:
            raise OfficeValidationError(f"{where} 不能为空")
        return ""
    if isinstance(value, str):
        text = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        text = str(value)
    else:
        raise OfficeValidationError(f"{where} 必须是字符串")
    if len(text) > MAX_BLOCK_TEXT:
        raise OfficeLimitError(f"{where} 超过 {MAX_BLOCK_TEXT} 字符上限")
    return text


def _cell_text(value: Any, where: str) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        if len(value) > MAX_BLOCK_TEXT:
            raise OfficeLimitError(f"{where} 超过 {MAX_BLOCK_TEXT} 字符上限")
        return value
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    raise OfficeValidationError(f"{where} 仅支持字符串/数字/布尔/空")


def _block_bool(value: Any, where: str, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
    raise OfficeValidationError(f"{where} 必须是布尔值")


def _normalize_blocks(blocks: Sequence[Any]) -> list[tuple[str, dict[str, Any]]]:
    """校验并规范化 blocks；返回 ``[(kind, payload), ...]``。"""
    if isinstance(blocks, (str, bytes)) or not isinstance(blocks, Sequence):
        raise OfficeValidationError("blocks 必须是数组")
    if len(blocks) == 0:
        raise OfficeValidationError("blocks 不能为空")
    if len(blocks) > MAX_BLOCKS:
        raise OfficeLimitError(f"blocks 超过 {MAX_BLOCKS} 条上限")

    normalized: list[tuple[str, dict[str, Any]]] = []
    for index, raw in enumerate(blocks):
        where = f"blocks[{index}]"
        if not isinstance(raw, Mapping):
            raise OfficeValidationError(f"{where} 必须是对象")
        kind = raw.get("type")
        if not isinstance(kind, str) or not kind.strip():
            raise OfficeValidationError(f"{where}.type 不能为空")
        kind = kind.strip().lower()

        if kind == "heading":
            text = _block_text(raw.get("text"), f"{where}.text", required=True)
            if not text.strip():
                raise OfficeValidationError(f"{where}.text 不能为空")
            level_value = raw.get("level", 1)
            if isinstance(level_value, bool) or not isinstance(level_value, (int, str)):
                raise OfficeValidationError(f"{where}.level 必须是 1-3 的整数")
            try:
                level = int(level_value)
            except (TypeError, ValueError) as exc:
                raise OfficeValidationError(f"{where}.level 必须是 1-3 的整数") from exc
            if level < 1 or level > 3:
                raise OfficeValidationError(f"{where}.level 必须是 1-3 的整数")
            normalized.append(("heading", {"text": text, "level": level}))
            continue

        if kind == "paragraph":
            text = _block_text(raw.get("text"), f"{where}.text", required=False)
            normalized.append(("paragraph", {"text": text}))
            continue

        if kind == "bullet":
            items_raw = raw.get("items")
            if items_raw is not None:
                if isinstance(items_raw, (str, bytes)) or not isinstance(items_raw, Sequence):
                    raise OfficeValidationError(f"{where}.items 必须是字符串数组")
                items = [
                    _block_text(item, f"{where}.items[{item_index}]", required=False)
                    for item_index, item in enumerate(items_raw)
                ]
                if not items:
                    raise OfficeValidationError(f"{where}.items 不能为空")
            else:
                items = [_block_text(raw.get("text"), f"{where}.text", required=True)]
            normalized.append(("bullets", {"items": items}))
            continue

        if kind == "table":
            rows_raw = raw.get("rows")
            if isinstance(rows_raw, (str, bytes)) or not isinstance(rows_raw, Sequence):
                raise OfficeValidationError(f"{where}.rows 必须是二维数组")
            if not rows_raw:
                raise OfficeValidationError(f"{where}.rows 不能为空")
            if len(rows_raw) > MAX_TABLE_ROWS:
                raise OfficeLimitError(f"{where}.rows 超过 {MAX_TABLE_ROWS} 行上限")
            rows: list[list[str]] = []
            width = 0
            for row_index, row_raw in enumerate(rows_raw):
                if isinstance(row_raw, (str, bytes)) or not isinstance(row_raw, Sequence):
                    raise OfficeValidationError(f"{where}.rows[{row_index}] 必须是数组")
                if not row_raw:
                    raise OfficeValidationError(f"{where}.rows[{row_index}] 不能为空")
                if len(row_raw) > MAX_TABLE_COLS:
                    raise OfficeLimitError(f"{where}.rows[{row_index}] 超过 {MAX_TABLE_COLS} 列上限")
                width = max(width, len(row_raw))
                rows.append(
                    [
                        _cell_text(value, f"{where}.rows[{row_index}][{cell_index}]")
                        for cell_index, value in enumerate(row_raw)
                    ]
                )
            if len(rows) * width > MAX_TABLE_CELLS:
                raise OfficeLimitError(f"{where} 超过 {MAX_TABLE_CELLS} 单元格上限")
            header = _block_bool(raw.get("header"), f"{where}.header")
            normalized.append(("table", {"rows": rows, "header": header}))
            continue

        raise OfficeValidationError(
            f"{where}.type 非法：{kind!r}（支持 heading/paragraph/bullet/table）"
        )
    return normalized


def _verify_written_docx(
    path: Path,
    expected_paragraphs: list[str],
    expected_tables: list[list[list[str]]],
) -> tuple[int, int]:
    """重新打开生成文件，逐字校验段落与表格；返回 (段落数, 表格数)。"""
    assert_office_archive(path, "word/document.xml")
    try:
        document = Document(str(path))
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都归为回读失败
        raise OfficeVerificationError("回读校验失败：python-docx 无法打开生成的文件") from exc

    actual_paragraphs = [paragraph.text for paragraph in document.paragraphs]
    if actual_paragraphs != expected_paragraphs:
        mismatch = next(
            (
                index
                for index, (actual, expected) in enumerate(
                    zip(actual_paragraphs, expected_paragraphs)
                )
                if actual != expected
            ),
            None,
        )
        raise OfficeVerificationError(
            "回读校验失败：段落内容不一致"
            f"（实际 {len(actual_paragraphs)} 段 / 期望 {len(expected_paragraphs)} 段"
            + (f"，首个差异 index={mismatch}" if mismatch is not None else "")
            + "）"
        )

    actual_tables = [
        [[cell.text for cell in row.cells] for row in table.rows]
        for table in document.tables
    ]
    if actual_tables != expected_tables:
        raise OfficeVerificationError(
            f"回读校验失败：表格内容不一致（实际 {len(actual_tables)} 个表 / "
            f"期望 {len(expected_tables)} 个表）"
        )
    return len(actual_paragraphs), len(actual_tables)


def write_docx(
    path: str | Path,
    blocks: Sequence[Any],
    *,
    title: str | None = None,
    overwrite: bool = True,
) -> DocxWriteSummary:
    """按 blocks 生成 .docx（可带标题），写后回读校验。"""
    target = Path(path)
    if target.exists() and target.is_dir():
        raise OfficeValidationError("目标路径是目录，无法写入 .docx")
    if target.exists() and not overwrite:
        raise OfficeConflictError("目标文件已存在且 overwrite=false")

    if title is not None:
        if not isinstance(title, str):
            raise OfficeValidationError("title 必须是字符串")
        if len(title) > MAX_BLOCK_TEXT:
            raise OfficeLimitError(f"title 超过 {MAX_BLOCK_TEXT} 字符上限")
        title = title if title.strip() else None

    normalized = _normalize_blocks(blocks)

    document = Document()
    expected_paragraphs: list[str] = []
    expected_tables: list[list[list[str]]] = []

    if title:
        document.add_heading(title, level=0)
        document.core_properties.title = title
        expected_paragraphs.append(title)

    for kind, payload in normalized:
        if kind == "heading":
            document.add_heading(payload["text"], level=payload["level"])
            expected_paragraphs.append(payload["text"])
        elif kind == "paragraph":
            document.add_paragraph(payload["text"])
            expected_paragraphs.append(payload["text"])
        elif kind == "bullets":
            for text in payload["items"]:
                document.add_paragraph(text, style="List Bullet")
                expected_paragraphs.append(text)
        else:  # table
            rows: list[list[str]] = payload["rows"]
            columns = max(len(row) for row in rows)
            table = document.add_table(rows=len(rows), cols=columns)
            table.style = "Table Grid"
            matrix = [["" for _ in range(columns)] for _ in rows]
            for row_index, row in enumerate(rows):
                for column_index, value in enumerate(row):
                    table.cell(row_index, column_index).text = value
                    matrix[row_index][column_index] = value
            if payload["header"] and rows:
                for column_index in range(columns):
                    for run in table.cell(0, column_index).paragraphs[0].runs:
                        run.bold = True
            expected_tables.append(matrix)

    with staged_path(target) as tmp_path:
        document.save(str(tmp_path))

    paragraph_count, table_count = _verify_written_docx(
        target, expected_paragraphs, expected_tables
    )
    return DocxWriteSummary(
        path=str(target),
        size=target.stat().st_size,
        paragraph_count=paragraph_count,
        table_count=table_count,
        block_count=len(normalized),
        title=title,
        verified=True,
    )


def _render_paragraph(item: Mapping[str, Any]) -> str:
    style = str(item.get("style") or "")
    text = str(item.get("text") or "")
    if style in ("Title", "Heading 1", "Heading 2", "Heading 3"):
        return f"[{style}] {text}"
    if style == "List Bullet":
        return f"- {text}"
    return text


def read_docx(
    path: str | Path,
    *,
    max_paragraphs: int = DEFAULT_MAX_PARAGRAPHS,
    max_table_rows: int = DEFAULT_MAX_TABLE_ROWS,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> DocxReadResult:
    """读取 docx 的段落（含样式）与表格，按上限截断并给出原因。"""
    target = Path(path)
    if target.is_dir():
        raise OfficeValidationError("目标路径是目录，无法读取 .docx")
    assert_office_archive(target, "word/document.xml")

    max_paragraphs = max(1, int(max_paragraphs))
    max_table_rows = max(1, int(max_table_rows))
    max_chars = max(1, int(max_chars))

    try:
        document = Document(str(target))
    except Exception as exc:  # noqa: BLE001 - 损坏文件统一给格式错误
        raise OfficeFormatError("docx 解析失败（文件可能已损坏）") from exc

    total_paragraphs = len(document.paragraphs)
    total_tables = len(document.tables)
    reasons: list[str] = []

    paragraphs: list[dict[str, Any]] = []
    for paragraph in document.paragraphs[:max_paragraphs]:
        try:
            style_name = paragraph.style.name if paragraph.style is not None else ""
        except (AttributeError, KeyError):
            style_name = ""
        paragraphs.append({"text": paragraph.text, "style": style_name})
    if total_paragraphs > max_paragraphs:
        reasons.append(f"段落超过 {max_paragraphs} 条上限，已截断")

    tables: list[list[list[str]]] = []
    read_rows = 0
    for table_index, table in enumerate(document.tables):
        if table_index >= DEFAULT_MAX_TABLES:
            reasons.append(f"表格超过 {DEFAULT_MAX_TABLES} 个上限，已截断")
            break
        rows: list[list[str]] = []
        for row in table.rows:
            if read_rows >= max_table_rows:
                break
            rows.append([cell.text for cell in row.cells])
            read_rows += 1
        tables.append(rows)
        if read_rows >= max_table_rows:
            break
    if read_rows >= max_table_rows and total_tables > 0:
        total_rows = sum(len(table.rows) for table in document.tables)
        if total_rows > max_table_rows:
            reasons.append(f"表格行超过 {max_table_rows} 行上限，已截断")

    lines: list[str] = [_render_paragraph(item) for item in paragraphs]
    for table_index, rows in enumerate(tables):
        lines.append(f"[表格 {table_index + 1}]")
        lines.extend("\t".join(row) for row in rows)
    content = "\n".join(lines)

    truncated = bool(reasons)
    if len(content) > max_chars:
        content = content[:max_chars]
        truncated = True
        reasons.append(f"文本超过 {max_chars} 字符上限，已截断")

    return DocxReadResult(
        path=str(target),
        paragraph_count=total_paragraphs,
        table_count=total_tables,
        paragraphs=paragraphs,
        tables=tables,
        content=content,
        char_count=len(content),
        truncated=truncated,
        truncation_reasons=reasons,
    )


__all__ = [
    "DEFAULT_MAX_CHARS",
    "DEFAULT_MAX_PARAGRAPHS",
    "DEFAULT_MAX_TABLES",
    "DEFAULT_MAX_TABLE_ROWS",
    "DOCX_EXTENSION",
    "DocxReadResult",
    "DocxWriteSummary",
    "read_docx",
    "write_docx",
]