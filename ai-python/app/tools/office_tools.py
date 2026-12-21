"""本文件用途
------------
D1-1 Office 工具链执行层：``office_docx_write`` / ``office_xlsx_write`` / ``office_read``。

依据
----
- ``doc/电子规划/ag/cards/D1-1-OFFICE-TOOLCHAIN.md`` §1/§3/§4
- ``doc/电子规划/ag/AG-StageD-派发说明.md`` §0/§2（docx+xlsx 首批、不新增依赖）
- ``doc/安全沙箱设计.md`` §3.1/§3.2：路径白名单复用 ``sandbox_guard``，不自造宽松逻辑
- ``app/safety/permission_policy.py``：write 工具映射 ``Capability.WRITE``、read 映射
  ``Capability.READ``，路径必需口径与 ``file_write`` / ``file_read`` 一致

安全口径
--------
1. **仅工作区**：先用 ``resolve_safe_path``（含 output/temp 默认根）解析，再额外用
   ``is_path_allowed(resolved, [workspace])`` 收窄到当前 Agent 工作区；未配置工作区即拒绝。
2. **路径形态**：拒绝含 ``..`` 段的路径、工作区外绝对路径、symlink/junction 逃逸
   （``Path.resolve`` 后越界即拒）；仅允许 ``.docx`` / ``.xlsx``。
3. **失败语义**：越权/超大小等安全类拒绝沿用 ``ApiError``（与 file_* 一致，由
   orchestrator 回灌提示）；格式/内容/回读校验失败返回 ``ToolResult(ok=False)``，
   绝不伪造成功。
4. 写后回读校验由 ``app/office`` 完成（zip 签名 + 段落/表格/工作表/单元格逐项比对）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Optional

from app.core.config import settings
from app.office.docx_io import DOCX_EXTENSION, read_docx, write_docx
from app.office.errors import OfficeError
from app.office.xlsx_io import XLSX_EXTENSION, read_xlsx, write_xlsx
from app.safety.sandbox_guard import (
    normalize_agent_path,
    PathNotAllowedError,
    assert_file_size_allowed,
    assert_file_type_allowed,
    is_path_allowed,
    resolve_safe_path,
)
from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

logger = logging.getLogger(__name__)

OFFICE_DOCX_WRITE_TOOL = "office_docx_write"
OFFICE_XLSX_WRITE_TOOL = "office_xlsx_write"
OFFICE_READ_TOOL = "office_read"

OFFICE_TOOL_NAMES: frozenset[str] = frozenset(
    {OFFICE_DOCX_WRITE_TOOL, OFFICE_XLSX_WRITE_TOOL, OFFICE_READ_TOOL}
)

_OFFICE_EXTENSIONS = frozenset({DOCX_EXTENSION, XLSX_EXTENSION})

#: 工具输入 schema（含结构化 blocks/sheets）；registry 的 ``input_schema`` 直接透传给
#: LLM function-calling（orchestrator 既有能力），``parameters`` 仍登记键名用于参数裁剪。
OFFICE_DOCX_WRITE_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {
            "type": "string",
            "description": "目标 .docx 绝对路径（必须在当前工作区内）",
        },
        "blocks": {
            "type": "array",
            "description": "内容块数组（按顺序渲染）",
            "items": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": ["heading", "paragraph", "bullet", "table"],
                    },
                    "text": {
                        "type": "string",
                        "description": "heading/paragraph/bullet 的文本",
                    },
                    "level": {
                        "type": "integer",
                        "description": "heading 级别 1-3（默认 1）",
                    },
                    "items": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "bullet 的多条文本（与 text 二选一）",
                    },
                    "rows": {
                        "type": "array",
                        "items": {"type": "array", "items": {}},
                        "description": "table 的二维单元格（字符串/数字/布尔/空）",
                    },
                    "header": {
                        "type": "boolean",
                        "description": "table 首行是否加粗作为表头",
                    },
                },
                "required": ["type"],
            },
        },
        "title": {
            "type": "string",
            "description": "文档标题（可选，写入 Title 样式）",
        },
        "overwrite": {
            "type": "boolean",
            "description": "文件已存在时是否覆盖（默认 true；false 则拒绝）",
        },
    },
    "required": ["path", "blocks"],
}

OFFICE_XLSX_WRITE_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {
            "type": "string",
            "description": "目标 .xlsx 绝对路径（必须在当前工作区内）",
        },
        "sheets": {
            "type": "array",
            "description": "工作表数组（按顺序创建）",
            "items": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "工作表名（≤31 字符；缺省 Sheet1/Sheet2...）",
                    },
                    "header": {
                        "type": "boolean",
                        "description": "首行是否加粗并冻结为表头",
                    },
                    "rows": {
                        "type": "array",
                        "items": {"type": "array", "items": {}},
                        "description": (
                            "二维单元格数组；字符串/数字/布尔/空，"
                            "以 = 开头的字符串原样写成公式"
                        ),
                    },
                },
                "required": ["rows"],
            },
        },
        "overwrite": {
            "type": "boolean",
            "description": "文件已存在时是否覆盖（默认 true；false 则拒绝）",
        },
    },
    "required": ["path", "sheets"],
}

OFFICE_READ_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {
            "type": "string",
            "description": "待读取的 .docx / .xlsx 绝对路径（必须在当前工作区内）",
        },
    },
    "required": ["path"],
}


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _failed(
    tool: str,
    message: str,
    *,
    start: float,
    code: str = "office_error",
) -> ToolResult:
    return ToolResult(
        tool=tool,
        ok=False,
        data={"code": code},
        message=message,
        elapsed_ms=_elapsed_ms(start),
    )


def _reject_dotdot(raw: str) -> None:
    """显式拒绝任何 ``..`` 段（即使解析后仍在工作区内）。"""
    if any(segment == ".." for segment in raw.replace("\\", "/").split("/")):
        logger.warning("office 工具拒绝含 .. 的路径：%s", raw)
        raise PathNotAllowedError(raw)


def _workspace_root(workspace_path: Optional[str]) -> Path:
    """工作区根；未配置时 fail-closed（office 产物只允许落在工作区）。"""
    if not isinstance(workspace_path, str) or not workspace_path.strip():
        raise PathNotAllowedError(workspace_path or "")
    return Path(workspace_path).expanduser()


def _resolve_workspace_file(
    path: Any,
    workspace_path: Optional[str],
    *,
    workspace_paths: Optional[list[str]] = None,
    must_exist: bool,
    allowed_exts: frozenset[str],
) -> Path:
    """解析并收窄到工作区（含 LA-13 关联文件夹）内的指定扩展名路径。

    Raises:
        ApiError: path 非法（400）或读取目标不存在（404）。
        PathNotAllowedError: 工作区外 / ``..`` / symlink 逃逸 / 未配置工作区。
        OfficeValidationError: 扩展名不在白名单。
    """
    if not isinstance(path, str) or not path.strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "path 必须是非空字符串", http_status=400)
    raw = path.strip()
    _reject_dotdot(raw)

    root = _workspace_root(workspace_path)
    extra_roots: list[Path] = []
    for extra in workspace_paths or []:
        if isinstance(extra, str) and extra.strip():
            candidate = Path(extra).expanduser().resolve(strict=False)
            if candidate not in extra_roots and candidate != root.resolve(strict=False):
                extra_roots.append(candidate)
    normalized = normalize_agent_path(raw, str(root))
    resolved = resolve_safe_path(
        normalized,
        workspace_path=str(root),
        workspace_paths=workspace_paths,
        must_exist=must_exist,
    )
    if not is_path_allowed(resolved, [root, *extra_roots]):
        logger.warning("office 工具拒绝工作区外路径：%s", raw)
        raise PathNotAllowedError(raw)

    # 安全修复 #4：敏感文件名兜底（与 file_read/file_write 共用同一判定）
    from app.context.security import is_sensitive_relpath  # noqa: WPS433

    if is_sensitive_relpath(resolved.name) or is_sensitive_relpath(str(resolved)):
        logger.warning("office 工具拒绝敏感文件：%s", resolved.name)
        raise ApiError(ErrorCode.FORBIDDEN, "拒绝访问敏感文件", http_status=403)

    extension = resolved.suffix.lower()
    if extension not in allowed_exts:
        allowed = "/".join(sorted(allowed_exts))
        raise OfficeError(
            f"仅支持 {allowed} 扩展名（收到 {extension or '无扩展名'}）",
            code="invalid_input",
        )
    return resolved


def _coerce_json_list(value: Any, field_name: str) -> list[Any]:
    """LLM 有时把数组序列化为 JSON 字符串；两种形态都接受，其余拒绝。"""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise OfficeError(
                f"{field_name} 不是合法 JSON 数组：{exc.msg}", code="invalid_input"
            ) from exc
    if isinstance(value, tuple):
        value = list(value)
    if not isinstance(value, list):
        raise OfficeError(f"{field_name} 必须是数组", code="invalid_input")
    return value


def _coerce_bool(value: Any, field_name: str, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes", "y"):
            return True
        if low in ("false", "0", "no", "n"):
            return False
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise OfficeError(f"{field_name} 必须是布尔值", code="invalid_input")


def _enforce_written_size(target: Path) -> None:
    """生成文件大小复核（与 file_read_max_mb 同一口径）；超限删除并拒绝。"""
    limit_bytes = settings.file_read_max_mb * 1024 * 1024
    try:
        size = target.stat().st_size
    except OSError as exc:
        raise OfficeError("写入后无法获取文件大小", code="verify_failed") from exc
    if size > limit_bytes:
        try:
            target.unlink()
        except OSError:
            logger.warning("删除超限生成文件失败：%s", target)
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"生成文件超过上限 {settings.file_read_max_mb}MB",
            http_status=413,
        )


async def office_docx_write(
    path: str,
    blocks: Any,
    title: Optional[str] = None,
    overwrite: bool = True,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """按结构化 blocks 生成 .docx（标题/段落/列表/表格），写后回读校验。"""
    start = time.perf_counter()
    assert_tool_invokable(OFFICE_DOCX_WRITE_TOOL)
    enforce_rate_limit(agent_id)

    try:
        target = _resolve_workspace_file(
            path,
            workspace_path,
            workspace_paths=workspace_paths,
            must_exist=False,
            allowed_exts=frozenset({DOCX_EXTENSION}),
        )
        assert_file_type_allowed(target, mode="write")

        # R-01：python-docx 是同步 IO，卸载到线程池，避免大文档生成期间阻塞事件循环
        # （WS 心跳/审批/stop 仍需可调度）。签名与返回结构不变。
        def _write() -> Any:
            summary = write_docx(
                target,
                _coerce_json_list(blocks, "blocks"),
                title=title,
                overwrite=_coerce_bool(overwrite, "overwrite", default=True),
            )
            _enforce_written_size(target)
            return summary

        summary = await asyncio.to_thread(_write)
    except (PathNotAllowedError, ApiError):
        raise
    except OfficeError as exc:
        logger.info("office_docx_write 失败：%s", exc)
        return _failed(OFFICE_DOCX_WRITE_TOOL, str(exc), start=start, code=exc.code)
    except Exception as exc:  # noqa: BLE001 - 不把底层异常/堆栈回显给模型
        logger.exception("office_docx_write 内部错误")
        return _failed(
            OFFICE_DOCX_WRITE_TOOL,
            f"生成 .docx 失败（内部错误：{type(exc).__name__}）",
            start=start,
        )

    return ToolResult(
        tool=OFFICE_DOCX_WRITE_TOOL,
        ok=True,
        data=summary.to_dict(),
        message=(
            f"已生成 Word 文档（回读校验通过）：{summary.paragraph_count} 段 / "
            f"{summary.table_count} 表，{summary.size} 字节"
        ),
        elapsed_ms=_elapsed_ms(start),
    )


async def office_xlsx_write(
    path: str,
    sheets: Any,
    overwrite: bool = True,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """按 sheets 生成 .xlsx（多 sheet/表头/数字/字符串/公式原样），写后回读校验。"""
    start = time.perf_counter()
    assert_tool_invokable(OFFICE_XLSX_WRITE_TOOL)
    enforce_rate_limit(agent_id)

    try:
        target = _resolve_workspace_file(
            path,
            workspace_path,
            workspace_paths=workspace_paths,
            must_exist=False,
            allowed_exts=frozenset({XLSX_EXTENSION}),
        )
        assert_file_type_allowed(target, mode="write")

        # R-01：同步 xlsx 写入卸载到线程池（同上）。
        def _write() -> Any:
            summary = write_xlsx(
                target,
                _coerce_json_list(sheets, "sheets"),
                overwrite=_coerce_bool(overwrite, "overwrite", default=True),
            )
            _enforce_written_size(target)
            return summary

        summary = await asyncio.to_thread(_write)
    except (PathNotAllowedError, ApiError):
        raise
    except OfficeError as exc:
        logger.info("office_xlsx_write 失败：%s", exc)
        return _failed(OFFICE_XLSX_WRITE_TOOL, str(exc), start=start, code=exc.code)
    except Exception as exc:  # noqa: BLE001 - 不把底层异常/堆栈回显给模型
        logger.exception("office_xlsx_write 内部错误")
        return _failed(
            OFFICE_XLSX_WRITE_TOOL,
            f"生成 .xlsx 失败（内部错误：{type(exc).__name__}）",
            start=start,
        )

    return ToolResult(
        tool=OFFICE_XLSX_WRITE_TOOL,
        ok=True,
        data=summary.to_dict(),
        message=(
            f"已生成 Excel 工作簿（回读校验通过）：{summary.sheet_count} 个工作表 / "
            f"{summary.row_count} 行 / {summary.formula_count} 个公式，{summary.size} 字节"
        ),
        elapsed_ms=_elapsed_ms(start),
    )


async def office_read(
    path: str,
    *,
    workspace_path: Optional[str] = None,
    workspace_paths: Optional[list[str]] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """读取工作区内 .docx（段落/表格）或 .xlsx（单元格），按上限截断并标注。"""
    start = time.perf_counter()
    assert_tool_invokable(OFFICE_READ_TOOL)
    enforce_rate_limit(agent_id)

    try:
        target = _resolve_workspace_file(
            path,
            workspace_path,
            workspace_paths=workspace_paths,
            must_exist=True,
            allowed_exts=_OFFICE_EXTENSIONS,
        )
        if not target.is_file():
            return _failed(
                OFFICE_READ_TOOL, "目标路径不是文件，无法读取", start=start,
                code="invalid_input",
            )
        # 与 file_read 同序：先类型、再大小，最后才解析内容（防大文件打爆内存）
        assert_file_type_allowed(target, mode="read")
        assert_file_size_allowed(target)

        extension = target.suffix.lower()
        # R-01：docx/xlsx 解析是同步 IO，卸载到线程池；返回结构不变。
        if extension == DOCX_EXTENSION:
            result = await asyncio.to_thread(
                read_docx, target, max_chars=settings.file_read_max_chars
            )
        else:
            result = await asyncio.to_thread(
                read_xlsx, target, max_chars=settings.file_read_max_chars
            )
    except (PathNotAllowedError, ApiError):
        raise
    except OfficeError as exc:
        logger.info("office_read 失败：%s", exc)
        return _failed(OFFICE_READ_TOOL, str(exc), start=start, code=exc.code)
    except Exception as exc:  # noqa: BLE001 - 不把底层异常/堆栈回显给模型
        logger.exception("office_read 内部错误")
        return _failed(
            OFFICE_READ_TOOL,
            f"读取 Office 文件失败（内部错误：{type(exc).__name__}）",
            start=start,
        )

    if extension == DOCX_EXTENSION:
        message = (
            f"读取 .docx 成功：{result.paragraph_count} 段 / "
            f"{result.table_count} 表，{result.char_count} 字符"
        )
    else:
        message = (
            f"读取 .xlsx 成功：{result.sheet_count} 个工作表，"
            f"{result.char_count} 字符"
        )
    if result.truncated:
        message += "（已截断：" + "；".join(result.truncation_reasons) + "）"

    return ToolResult(
        tool=OFFICE_READ_TOOL,
        ok=True,
        data=result.to_dict(),
        message=message,
        truncated=result.truncated,
        elapsed_ms=_elapsed_ms(start),
    )


__all__ = [
    "OFFICE_DOCX_WRITE_INPUT_SCHEMA",
    "OFFICE_DOCX_WRITE_TOOL",
    "OFFICE_READ_INPUT_SCHEMA",
    "OFFICE_READ_TOOL",
    "OFFICE_TOOL_NAMES",
    "OFFICE_XLSX_WRITE_INPUT_SCHEMA",
    "OFFICE_XLSX_WRITE_TOOL",
    "office_docx_write",
    "office_read",
    "office_xlsx_write",
]