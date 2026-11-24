"""Office 工具链错误类型（D1-1）。

约定
----
- 错误只携带可安全回显的中文说明与稳定 ``code``，不含堆栈/环境/密钥；
- ``OfficeError`` 及子类由 ``app/tools/office_tools.py`` 统一收敛为
  ``ToolResult(ok=False)``；路径越权（``PathNotAllowedError``）不在此列，
  仍按既有 file_* 语义抛出（由 orchestrator 回灌路径提示）。
"""

from __future__ import annotations


class OfficeError(Exception):
    """Office 读写基类错误。"""

    code = "office_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class OfficeValidationError(OfficeError):
    """入参结构非法（blocks/sheets/扩展名/布尔值等）。"""

    code = "invalid_input"


class OfficeFormatError(OfficeError):
    """文件不是有效的 Office（zip）容器或缺少必需条目。"""

    code = "invalid_format"


class OfficeLimitError(OfficeError):
    """超过输入/解压/内容上限。"""

    code = "limit_exceeded"


class OfficeConflictError(OfficeError):
    """目标已存在且未允许覆盖。"""

    code = "already_exists"


class OfficeVerificationError(OfficeError):
    """写入后回读校验失败（不伪造成功）。"""

    code = "verify_failed"


__all__ = [
    "OfficeConflictError",
    "OfficeError",
    "OfficeFormatError",
    "OfficeLimitError",
    "OfficeValidationError",
    "OfficeVerificationError",
]