"""内容寻址 blob 与原子写（AG-4）。

布局
----
``<snapshot_root>/blobs/<sha256[:2]>/<sha256>`` —— 跨 task/checkpoint 去重；
同内容只落一份。blob 只增不改，读取时重新校验 sha256。

原子性
------
``atomic_write_bytes`` 在目标目录内建临时文件 → ``flush`` + ``fsync`` →
``os.replace`` 覆盖目标。失败时清理临时文件，目标文件保持旧内容。
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from app.workspace.errors import BlobIntegrityError

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_READ_CHUNK = 1 << 20


def is_sha256_hex(value: str) -> bool:
    """是否为规范的小写 64 位十六进制 sha256。"""
    return isinstance(value, str) and bool(_SHA256_RE.fullmatch(value))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """流式计算文件 sha256（不整读，供回滚前冲突检测使用）。"""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(_READ_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """原子替换写入：临时文件 + fsync + ``os.replace``。"""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-ag4-", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def decode_text(data: bytes) -> str | None:
    """把文件字节解码为文本；含 NUL 或无法解码时返回 ``None``（视为二进制）。

    编码顺序与 ``file_tools`` 保持一致：UTF-8（含 BOM）/ GB18030。
    """
    if b"\x00" in data[:8192]:
        return None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def looks_binary(data: bytes) -> bool:
    return decode_text(data) is None


class BlobStore:
    """只增不改的内容寻址存储。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def path_for(self, digest: str) -> Path:
        if not is_sha256_hex(digest):
            raise BlobIntegrityError(f"非法 blob 摘要：{digest!r}")
        return self.root / digest[:2] / digest

    def put(self, data: bytes, *, digest: str | None = None) -> str:
        """写入 blob；调用方已算好摘要时传 ``digest`` 可跳过一次重复哈希。"""
        digest = digest or sha256_bytes(data)
        target = self.path_for(digest)
        if target.is_file():
            return digest
        atomic_write_bytes(target, data)
        return digest

    def get(self, digest: str) -> bytes:
        target = self.path_for(digest)
        try:
            data = target.read_bytes()
        except FileNotFoundError as exc:
            raise BlobIntegrityError(f"blob 不存在：{digest}") from exc
        if not target.is_file() or sha256_bytes(data) != digest:
            raise BlobIntegrityError(f"blob 内容与摘要不一致：{digest}")
        return data

    def has(self, digest: str) -> bool:
        return self.path_for(digest).is_file()


__all__ = [
    "BlobStore",
    "atomic_write_bytes",
    "decode_text",
    "is_sha256_hex",
    "looks_binary",
    "sha256_bytes",
    "sha256_file",
]