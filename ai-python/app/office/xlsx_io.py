"""xlsx 读写（openpyxl 3.1.5）：多 sheet/表头/数字/字符串/公式，带写后回读校验。

sheets 结构（与 ``office_xlsx_write`` 工具 schema 一致）
-----------------------------------------------------
- ``{"name": "汇总", "header": true, "rows": [["列1", "列2"], ["A", 1]]}``；
- ``rows`` 为二维数组，单元格支持字符串/数字/布尔/空；以 ``=`` 开头的字符串
  **原样写成公式**（不做计算，也不改写文本）；
- ``header=true`` 时首行加粗并冻结首行（freeze_panes=A2）。

安全/失败口径
------------
- 输入规模有上限（sheet 数/行数/单元格数/单元格字符数），超限抛 ``OfficeLimitError``；
- 写入先落同目录临时文件再原子替换；随后重新打开逐单元格比对，不一致抛
  ``OfficeVerificationError``（不伪造成功）；
- 读取前校验 zip 签名与 ``xl/workbook.xml``；读取用 ``data_only=False``，
  公式单元格返回 ``=...`` 原文，便于验证 roundtrip。
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl import Workbook
from openpyxl.styles import Font

from app.office._common import assert_office_archive, staged_path
from app.office.errors import (
    OfficeConflictError,
    OfficeFormatError,
    OfficeLimitError,
    OfficeValidationError,
    OfficeVerificationError,
)

logger = logging.getLogger(__name__)

XLSX_EXTENSION = ".xlsx"

#: 单次写入的规模上限
MAX_SHEETS = 50
MAX_ROWS_PER_SHEET = 10_000
MAX_CELLS_PER_SHEET = 200_000
MAX_CELL_CHARS = 32_767  # Excel 单元格文本上限
MAX_SHEET_NAME_CHARS = 31

#: 读取默认上限（工具层可覆盖；``max_chars`` 会取 settings.file_read_max_chars）
DEFAULT_MAX_SHEETS = 20
DEFAULT_MAX_ROWS_PER_SHEET = 200
DEFAULT_MAX_CELLS = 5_000
DEFAULT_MAX_CHARS = 20_000

_EXCEL_ILLEGAL_SHEET_CHARS = frozenset("[]:*?/\\")


@dataclass(frozen=True)
class XlsxWriteSummary:
    """一次 xlsx 写入 + 回读校验后的结果。"""

    path: str
    size: int
    sheet_count: int
    row_count: int
    data_row_count: int
    cell_count: int
    formula_count: int
    sheet_names: list[str] = field(default_factory=list)
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "sheet_count": self.sheet_count,
            "row_count": self.row_count,
            "data_row_count": self.data_row_count,
            "cell_count": self.cell_count,
            "formula_count": self.formula_count,
            "sheet_names": self.sheet_names,
            "verified": self.verified,
        }


@dataclass(frozen=True)
class XlsxReadResult:
    """xlsx 读取摘要（按 sheet 的单元格 + 渲染文本，均受上限约束）。"""

    path: str
    sheet_count: int
    sheets: list[dict[str, Any]] = field(default_factory=list)
    content: str = ""
    char_count: int = 0
    formula_count: int = 0
    truncated: bool = False
    truncation_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "format": "xlsx",
            "sheet_count": self.sheet_count,
            "sheets": self.sheets,
            "content": self.content,
            "char_count": self.char_count,
            "formula_count": self.formula_count,
            "truncated": self.truncated,
            "truncation_reasons": self.truncation_reasons,
        }


@dataclass(frozen=True)
class _SheetData:
    name: str
    rows: list[list[Any]]
    header: bool


def _sheet_bool(value: Any, where: str, *, default: bool = False) -> bool:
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


def _sheet_name(value: Any, index: int, used: set[str]) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        name = f"Sheet{index + 1}"
    elif isinstance(value, str):
        name = value.strip()
    else:
        raise OfficeValidationError(f"sheets[{index}].name 必须是字符串")

    if not name:
        raise OfficeValidationError(f"sheets[{index}].name 不能为空")
    if len(name) > MAX_SHEET_NAME_CHARS:
        raise OfficeValidationError(
            f"sheets[{index}].name 超过 {MAX_SHEET_NAME_CHARS} 字符上限"
        )
    if any(char in _EXCEL_ILLEGAL_SHEET_CHARS for char in name):
        raise OfficeValidationError(
            f"sheets[{index}].name 含 Excel 禁止字符（[]:*?/\\）"
        )
    if name.startswith("'") or name.endswith("'"):
        raise OfficeValidationError(f"sheets[{index}].name 不能以单引号开头/结尾")
    if name.casefold() in used:
        raise OfficeValidationError(f"sheets[{index}].name 重复：{name}")
    used.add(name.casefold())
    return name


def _normalize_cell(value: Any, where: str) -> Any:
    """单元格值：仅接受 str/int/float/bool/None；公式（= 开头字符串）原样保留。"""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise OfficeValidationError(f"{where} 不支持 NaN/Infinity")
        return value
    if isinstance(value, str):
        if len(value) > MAX_CELL_CHARS:
            raise OfficeLimitError(f"{where} 超过 {MAX_CELL_CHARS} 字符上限")
        return value
    raise OfficeValidationError(
        f"{where} 仅支持字符串/数字/布尔/空（公式请用以 = 开头的字符串）"
    )


def _normalize_sheets(sheets: Sequence[Any]) -> list[_SheetData]:
    if isinstance(sheets, (str, bytes)) or not isinstance(sheets, Sequence):
        raise OfficeValidationError("sheets 必须是数组")
    if len(sheets) == 0:
        raise OfficeValidationError("sheets 不能为空")
    if len(sheets) > MAX_SHEETS:
        raise OfficeLimitError(f"sheets 超过 {MAX_SHEETS} 个工作表上限")

    used: set[str] = set()
    normalized: list[_SheetData] = []
    for index, raw in enumerate(sheets):
        where = f"sheets[{index}]"
        if not isinstance(raw, Mapping):
            raise OfficeValidationError(f"{where} 必须是对象")
        name = _sheet_name(raw.get("name"), index, used)
        header = _sheet_bool(raw.get("header"), f"{where}.header")
        rows_raw = raw.get("rows")
        if isinstance(rows_raw, (str, bytes)) or not isinstance(rows_raw, Sequence):
            raise OfficeValidationError(f"{where}.rows 必须是二维数组")
        if len(rows_raw) > MAX_ROWS_PER_SHEET:
            raise OfficeLimitError(f"{where}.rows 超过 {MAX_ROWS_PER_SHEET} 行上限")

        rows: list[list[Any]] = []
        cell_count = 0
        for row_index, row_raw in enumerate(rows_raw):
            if isinstance(row_raw, (str, bytes)) or not isinstance(row_raw, Sequence):
                raise OfficeValidationError(f"{where}.rows[{row_index}] 必须是数组")
            row = [
                _normalize_cell(value, f"{where}.rows[{row_index}][{cell_index}]")
                for cell_index, value in enumerate(row_raw)
            ]
            cell_count += len(row)
            if cell_count > MAX_CELLS_PER_SHEET:
                raise OfficeLimitError(f"{where} 超过 {MAX_CELLS_PER_SHEET} 单元格上限")
            rows.append(row)

        normalized.append(_SheetData(name=name, rows=rows, header=header))
    return normalized


def _same_cell(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return float(expected) == float(actual)
    return expected == actual


def _verify_written_xlsx(path: Path, expected: list[_SheetData]) -> None:
    """重新打开生成文件，逐 sheet / 逐单元格比对；不一致抛 OfficeVerificationError。"""
    assert_office_archive(path, "xl/workbook.xml")
    try:
        workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=False)
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都归为回读失败
        raise OfficeVerificationError("回读校验失败：openpyxl 无法打开生成的文件") from exc
    try:
        names = list(workbook.sheetnames)
        expected_names = [sheet.name for sheet in expected]
        if names != expected_names:
            raise OfficeVerificationError(
                f"回读校验失败：工作表顺序不一致（实际 {names} / 期望 {expected_names}）"
            )
        for sheet in expected:
            worksheet = workbook[sheet.name]
            actual_rows = list(worksheet.iter_rows(values_only=True))
            if len(actual_rows) < len(sheet.rows):
                raise OfficeVerificationError(
                    f"回读校验失败：工作表 {sheet.name} 行数不足"
                    f"（实际 {len(actual_rows)} / 期望 {len(sheet.rows)}）"
                )
            for row_index, row in enumerate(sheet.rows):
                actual_row = actual_rows[row_index] if row_index < len(actual_rows) else ()
                for column_index, expected_value in enumerate(row):
                    actual_value = (
                        actual_row[column_index]
                        if column_index < len(actual_row)
                        else None
                    )
                    if not _same_cell(expected_value, actual_value):
                        raise OfficeVerificationError(
                            "回读校验失败：单元格不一致 "
                            f"({sheet.name}!R{row_index + 1}C{column_index + 1}，"
                            f"期望 {expected_value!r} / 实际 {actual_value!r})"
                        )
    finally:
        workbook.close()


def write_xlsx(
    path: str | Path,
    sheets: Sequence[Any],
    *,
    overwrite: bool = True,
) -> XlsxWriteSummary:
    """按 sheets 生成 .xlsx（多 sheet/表头/公式原样），写后回读校验。"""
    target = Path(path)
    if target.exists() and target.is_dir():
        raise OfficeValidationError("目标路径是目录，无法写入 .xlsx")
    if target.exists() and not overwrite:
        raise OfficeConflictError("目标文件已存在且 overwrite=false")

    normalized = _normalize_sheets(sheets)

    workbook = Workbook()
    row_count = 0
    data_row_count = 0
    cell_count = 0
    formula_count = 0

    for index, sheet in enumerate(normalized):
        worksheet = workbook.active if index == 0 else workbook.create_sheet()
        worksheet.title = sheet.name

        for row_index, row in enumerate(sheet.rows, start=1):
            for column_index, value in enumerate(row, start=1):
                worksheet.cell(row=row_index, column=column_index, value=value)
                cell_count += 1
                if isinstance(value, str) and value.startswith("="):
                    formula_count += 1
            row_count += 1
            if sheet.header and row_index == 1:
                continue
            data_row_count += 1

        if sheet.header and sheet.rows:
            width = max(len(row) for row in sheet.rows)
            for column_index in range(1, width + 1):
                worksheet.cell(row=1, column=column_index).font = Font(bold=True)
            worksheet.freeze_panes = "A2"

    with staged_path(target) as tmp_path:
        workbook.save(str(tmp_path))

    _verify_written_xlsx(target, normalized)
    return XlsxWriteSummary(
        path=str(target),
        size=target.stat().st_size,
        sheet_count=len(normalized),
        row_count=row_count,
        data_row_count=data_row_count,
        cell_count=cell_count,
        formula_count=formula_count,
        sheet_names=[sheet.name for sheet in normalized],
        verified=True,
    )


def _display_cell(value: Any) -> Any:
    """转换为可 JSON 序列化的展示值；None 保留用于尾部裁剪。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    return str(value)


def read_xlsx(
    path: str | Path,
    *,
    max_sheets: int = DEFAULT_MAX_SHEETS,
    max_rows_per_sheet: int = DEFAULT_MAX_ROWS_PER_SHEET,
    max_cells: int = DEFAULT_MAX_CELLS,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> XlsxReadResult:
    """读取 xlsx 各 sheet 的单元格（公式返回原文），按上限截断并给出原因。"""
    target = Path(path)
    if target.is_dir():
        raise OfficeValidationError("目标路径是目录，无法读取 .xlsx")
    assert_office_archive(target, "xl/workbook.xml")

    max_sheets = max(1, int(max_sheets))
    max_rows_per_sheet = max(1, int(max_rows_per_sheet))
    max_cells = max(1, int(max_cells))
    max_chars = max(1, int(max_chars))

    try:
        workbook = openpyxl.load_workbook(str(target), read_only=True, data_only=False)
    except Exception as exc:  # noqa: BLE001 - 损坏文件统一给格式错误
        raise OfficeFormatError("xlsx 解析失败（文件可能已损坏）") from exc

    reasons: list[str] = []
    sheets: list[dict[str, Any]] = []
    collected_cells = 0
    formula_count = 0
    try:
        total_sheets = len(workbook.sheetnames)
        for index, name in enumerate(workbook.sheetnames):
            if index >= max_sheets:
                reasons.append(f"工作表超过 {max_sheets} 个上限，已截断")
                break
            worksheet = workbook[name]
            rows: list[list[Any]] = []
            truncated_sheet = False
            for row in worksheet.iter_rows(values_only=True):
                if len(rows) >= max_rows_per_sheet:
                    truncated_sheet = True
                    break
                values: list[Any] = []
                for value in row:
                    display = _display_cell(value)
                    if isinstance(display, str) and display.startswith("="):
                        formula_count += 1
                    values.append(display)
                while values and values[-1] is None:
                    values.pop()
                remaining = max_cells - collected_cells
                if remaining <= 0:
                    truncated_sheet = True
                    break
                if len(values) > remaining:
                    values = values[:remaining]
                    truncated_sheet = True
                collected_cells += len(values)
                rows.append(values)
                if truncated_sheet:
                    break
            sheets.append({"name": name, "rows": rows})
            if truncated_sheet:
                reasons.append(f"工作表 {name} 超过行/单元格上限，已截断")
                if collected_cells >= max_cells:
                    if index + 1 < min(total_sheets, max_sheets):
                        reasons.append("单元格总数已达上限，后续工作表未读取")
                    break
    finally:
        workbook.close()

    lines: list[str] = []
    for sheet in sheets:
        lines.append(f"[{sheet['name']}]")
        for row in sheet["rows"]:
            lines.append("\t".join("" if value is None else str(value) for value in row))
    content = "\n".join(lines)

    truncated = bool(reasons)
    if len(content) > max_chars:
        content = content[:max_chars]
        truncated = True
        reasons.append(f"文本超过 {max_chars} 字符上限，已截断")

    return XlsxReadResult(
        path=str(target),
        sheet_count=total_sheets,
        sheets=sheets,
        content=content,
        char_count=len(content),
        formula_count=formula_count,
        truncated=truncated,
        truncation_reasons=reasons,
    )


__all__ = [
    "DEFAULT_MAX_CELLS",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_MAX_ROWS_PER_SHEET",
    "DEFAULT_MAX_SHEETS",
    "XLSX_EXTENSION",
    "XlsxReadResult",
    "XlsxWriteSummary",
    "read_xlsx",
    "write_xlsx",
]