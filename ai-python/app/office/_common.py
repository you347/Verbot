"""Office 共用工具：zip 容器校验 + 解压体积上限 + 同目录原子落盘。

为什么需要
----------
- docx/xlsx 本质是 zip；读前先校验签名与必需条目，损坏文件给明确
  ``OfficeFormatError``，而不是把 python-docx/openpyxl 的底层异常直接外泄；
- 压缩文件可能解压爆炸：文件大小已由工具层限制（``assert_file_size_allowed``），
  这里再加一层解压后总大小上限，避免 zip bomb 打爆内存；
- 写入先落同目录临时文件再 ``os.replace``，避免中途失败留下半个文件。
"""

from __future__ import annotations

import os
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.office.errors import OfficeFormatError, OfficeLimitError

#: 解压后总大小上限（含所有条目）；正常 docx/xlsx 远小于此值。
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024


def assert_office_archive(path: Path, required_entry: str) -> None:
    """校验 Office zip 签名、必需条目与解压体积上限。

    Raises:
        OfficeFormatError: 不是 zip / 缺少必需条目 / 无法读取。
        OfficeLimitError: 解压后总大小超过 ``MAX_UNCOMPRESSED_BYTES``。
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            total_uncompressed = sum(info.file_size for info in archive.infolist())
    except (zipfile.BadZipFile, OSError) as exc:
        raise OfficeFormatError("不是有效的 Office 文件（zip 容器损坏或无法读取）") from exc

    if required_entry not in names:
        raise OfficeFormatError(f"Office 文件缺少必需条目：{required_entry}")
    if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
        raise OfficeLimitError(
            f"Office 文件解压后超过上限 {MAX_UNCOMPRESSED_BYTES // (1024 * 1024)}MB"
        )


@contextmanager
def staged_path(target: Path) -> Iterator[Path]:
    """在同一目录生成临时文件，块成功结束后原子替换为 ``target``。

    失败时清理临时文件，不留下半成品；``target.parent`` 会被创建。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    try:
        yield tmp
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


__all__ = ["MAX_UNCOMPRESSED_BYTES", "assert_office_archive", "staged_path"]