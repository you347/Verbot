"""D1-1 Office 工具链：docx / xlsx 纯函数封装（写 / 读 / 回读校验）。

设计边界
--------
- 本包只做**格式层**：python-docx / openpyxl 的结构化读写与错误类型；
  路径白名单、权限、ToolResult 包装在 ``app/tools/office_tools.py``。
- 不新增依赖（python-docx 1.2.0 / openpyxl 3.1.5 已在 requirements）；
  不做 pptx / PDF / LibreOffice 转换。
- 写操作先落同目录临时文件再原子替换；成功后**回读校验**（zip 签名 + 内容计数），
  校验失败抛 ``OfficeVerificationError``，不返回假成功。
"""

from app.office.docx_io import (
    DOCX_EXTENSION,
    DocxReadResult,
    DocxWriteSummary,
    read_docx,
    write_docx,
)
from app.office.errors import (
    OfficeConflictError,
    OfficeError,
    OfficeFormatError,
    OfficeLimitError,
    OfficeValidationError,
    OfficeVerificationError,
)
from app.office.xlsx_io import (
    XLSX_EXTENSION,
    XlsxReadResult,
    XlsxWriteSummary,
    read_xlsx,
    write_xlsx,
)

__all__ = [
    "DOCX_EXTENSION",
    "XLSX_EXTENSION",
    "DocxReadResult",
    "DocxWriteSummary",
    "OfficeConflictError",
    "OfficeError",
    "OfficeFormatError",
    "OfficeLimitError",
    "OfficeValidationError",
    "OfficeVerificationError",
    "XlsxReadResult",
    "XlsxWriteSummary",
    "read_docx",
    "read_xlsx",
    "write_docx",
    "write_xlsx",
]