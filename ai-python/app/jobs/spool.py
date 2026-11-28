"""本文件用途
------------
Harness 后台 Job 的**共享输出 spool** 路径与游标读取工具（H3A-P1）。

依据契约
--------
- ``doc/电子规划/ag/design/R-Batch3A-规划.md`` §3.7（spool 布局）
- ``doc/电子规划/ag/design/Agent-Harness-执行面设计.md`` §5.3（spool 隔离）/
  §5.4（字节游标与 UTF-8 边界）
- ``doc/电子规划/ag/cards/H3A-P1-RUNNER-SPOOL.md``（接口冻结）

设计原则
--------
1. **路径只由数字 id + UUID 构造**：不接受模型/客户端传入的任意路径，
   拒绝 ``..``、绝对路径、盘符与任何非规范 UUID。
2. **spool 不得与沙箱 ``/output`` 目录重叠**：执行容器可写整个
   ``sandbox_output_path``，若 spool 落在其中，容器可能读取/篡改其它 Job 的日志。
3. **fail-closed**：spool 根不存在/不可写时 ``ensure_spool_available`` 抛
   ``SpoolUnavailableError``，后台提交必须拒绝，不得退化到宿主内存。
4. **游标按字节**：``read_chunk`` 的结束位置回退到 UTF-8 字符边界，
   不把多字节字符切成两半；单次读取上限 64KB（与 Java ``max-api-bytes`` 对齐）。
5. **不泄漏宿主路径**：对外只返回相对 ref；异常信息不拼接具体宿主路径。
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

#: 单次读取上限（与 ``HARNESS_OUTPUT_MAX_API_BYTES`` 默认值一致）
MAX_READ_BYTES = 64 * 1024

#: 规范 UUID（8-4-4-4-12，仅接受 36 字符形式；目录名统一小写）
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

#: SQL BIGINT 上限；超过即视为非法 id（避免构造出无意义目录）
_MAX_ID = 2**63 - 1


class SpoolUnavailableError(RuntimeError):
    """共享 spool 不可用（根不存在 / 不是目录 / 不可写 / 与沙箱输出重叠）。

    H3A-P2 必须把本异常视为**后台提交失败**（fail-closed），不得改走内存或
    宿主临时目录冒充成功。异常消息不包含宿主路径，可直接进 error_message。
    """


@dataclass(frozen=True)
class SpoolPaths:
    """一个 Job 在 spool 中的全部落盘位置。

    布局（R-Batch3A §3.7）::

        {root}/{user_id}/{task_id}/{job_id}/stdout.log
        {root}/{user_id}/{task_id}/{job_id}/stderr.log
        {root}/{user_id}/{task_id}/{job_id}/meta.json
        {root}/{user_id}/{task_id}/{job_id}/request.json

    ``request.json`` 由 H3A-P2 在提交时写入（重放真源）；本卡只冻结路径。
    """

    root: Path
    job_dir: Path
    stdout: Path
    stderr: Path
    meta: Path
    request: Path


def _numeric_segment(name: str, value: object) -> str:
    """校验并规范化数字 id（拒绝 bool / 字符串 / 负数 / 超 BIGINT）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} 必须是整数")
    if value < 0 or value > _MAX_ID:
        raise ValueError(f"{name} 超出允许范围")
    return str(value)


def _uuid_segment(job_id: object) -> str:
    """校验并规范化 UUID（只接受 36 字符规范形式，统一小写）。"""
    if not isinstance(job_id, str):
        raise ValueError("job_id 必须是 UUID 字符串")
    text = job_id.strip()
    if text != job_id or not _UUID_RE.fullmatch(text):
        raise ValueError("job_id 必须是规范 UUID")
    return text.lower()


def job_spool_paths(
    root: str | Path,
    *,
    user_id: int,
    task_id: int,
    job_id: str,
) -> SpoolPaths:
    """按 ``{user_id}/{task_id}/{job_id}`` 构造 Job spool 路径。

    - 只接受数字 id + 规范 UUID；``..``、路径分隔符、盘符一律拒绝；
    - 纯路径构造，不创建目录、不检查可写（可写性由 ``ensure_spool_available`` 负责）；
    - 根路径会 ``resolve``，返回的 ``root`` 为绝对路径。
    """
    base = Path(root).expanduser().resolve(strict=False)
    user_seg = _numeric_segment("user_id", user_id)
    task_seg = _numeric_segment("task_id", task_id)
    job_seg = _uuid_segment(job_id)

    job_dir = base / user_seg / task_seg / job_seg
    # 纵深防御：即使上游校验被绕过，也保证 job_dir 仍在 root 之下。
    try:
        job_dir.resolve(strict=False).relative_to(base)
    except ValueError as exc:  # pragma: no cover - 输入已在上面校验
        raise ValueError("非法 spool 路径") from exc

    return SpoolPaths(
        root=base,
        job_dir=job_dir,
        stdout=job_dir / "stdout.log",
        stderr=job_dir / "stderr.log",
        meta=job_dir / "meta.json",
        request=job_dir / "request.json",
    )


def safe_relative_ref(paths: SpoolPaths, root: str | Path) -> str:
    """返回 ``job_dir`` 相对 spool 根的 POSIX 引用（``{user_id}/{task_id}/{job_id}``）。

    只返回相对 ref，绝不把宿主绝对路径交给 Java/前端。若 ``job_dir`` 不在
    ``root`` 之下（或含有 ``..``），抛 ``ValueError``。
    """
    base = Path(root).expanduser().resolve(strict=False)
    job_dir = paths.job_dir.expanduser().resolve(strict=False)
    try:
        rel = job_dir.relative_to(base)
    except ValueError as exc:
        raise ValueError("spool 路径不在根目录下") from exc

    parts = rel.parts
    if not parts or rel.is_absolute() or any(part in ("", ".", "..") for part in parts):
        raise ValueError("非法 spool 相对引用")
    return "/".join(parts)


def _sandbox_output_root() -> Path | None:
    """解析沙箱 ``/output`` 宿主目录（配置不可用时返回 None，不阻断工具）。"""
    try:
        from app.core.config import settings

        return settings.sandbox_output_path.resolve(strict=False)
    except Exception:  # noqa: BLE001 - 纯安全检查，配置异常不应让路径工具崩溃
        return None


def _reject_output_overlap(resolved_root: Path) -> None:
    """拒绝 spool 与沙箱可写输出目录重叠（双向包含）。"""
    output_root = _sandbox_output_root()
    if output_root is None:
        return
    if (
        resolved_root == output_root
        or output_root in resolved_root.parents
        or resolved_root in output_root.parents
    ):
        raise SpoolUnavailableError("spool 根不得与沙箱输出目录重叠")


def _probe_writable(directory: Path) -> None:
    """在目录内创建并删除随机探针文件（验证真实写权限）。"""
    probe = directory / f".verbot-spool-probe-{os.getpid()}-{uuid.uuid4().hex}"
    try:
        fd = os.open(str(probe), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, b"ok")
        finally:
            os.close(fd)
    finally:
        try:
            probe.unlink()
        except OSError:
            pass


def ensure_spool_available(root: str | Path) -> None:
    """断言 spool 根存在、是目录且可写；不可用抛 ``SpoolUnavailableError``。

    通过“创建并删除一个随机探针文件”验证真实写权限（``os.access`` 在
    Windows/ACL 下不可靠）。**不会**自动创建根目录：部署侧负责建好
    ``.run/harness-spool``，缺失即 fail-closed。
    """
    try:
        resolved = Path(root).expanduser().resolve(strict=True)
    except FileNotFoundError as exc:
        raise SpoolUnavailableError("spool 根目录不存在") from exc
    except OSError as exc:
        raise SpoolUnavailableError("spool 根目录不可访问") from exc

    if not resolved.is_dir():
        raise SpoolUnavailableError("spool 根路径不是目录")

    _reject_output_overlap(resolved)

    try:
        _probe_writable(resolved)
    except OSError as exc:
        raise SpoolUnavailableError("spool 根目录不可写") from exc


def _utf8_complete_prefix(raw: bytes) -> int:
    """返回 ``raw`` 中“完整 UTF-8 字符”的字节长度。

    仅在末尾存在**不完整的多字节字符**时回退到该字符起始位置；
    非法起始字节按单字节处理（由 ``errors="replace"`` 解码），不会造成游标停滞。
    """
    n = len(raw)
    if n == 0:
        return 0

    index = n - 1
    back = 0
    while index >= 0 and (raw[index] & 0xC0) == 0x80 and back < 3:
        index -= 1
        back += 1
    if index < 0:
        # 整段都是续字节（游标落在字符中间）：不在这里猜，交给 replace 解码。
        return n

    lead = raw[index]
    if lead < 0x80:
        expected = 1
    elif 0xC2 <= lead <= 0xDF:
        expected = 2
    elif 0xE0 <= lead <= 0xEF:
        expected = 3
    elif 0xF0 <= lead <= 0xF4:
        expected = 4
    else:
        expected = 1

    available = n - index
    if available < expected:
        return index
    return n


def read_chunk(
    path: Path,
    *,
    cursor: int,
    max_bytes: int,
) -> tuple[str, int, int, bool]:
    """按字节游标读取一段 UTF-8 文本。

    Returns:
        ``(chunk, next_cursor, total_bytes, truncated_by_boundary)``

    - ``cursor``：起始字节偏移；等于/超过 EOF 时返回空 chunk，``next_cursor``
      收敛到当前文件大小（允许客户端从权威 EOF 重新对齐）。
    - ``max_bytes``：单次上限，``1 <= max_bytes <= 64KB``；结束位置若落在多字节
      字符中间则**回退到字符边界**，此情况 ``truncated_by_boundary=True``，
      ``next_cursor`` 停在该字符起始处（不回退则不丢字节）。
    - 文件不存在（非终态/尚未创建）：返回空 chunk，``total_bytes=0``，
      ``next_cursor`` 保持调用方传入值。
    - 文件含非法 UTF-8 字节：按 ``errors="replace"`` 解码，不抛异常；
      字节游标仍按原始字节推进，保证可恢复。
    """
    if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
        raise ValueError("cursor 必须是非负整数")
    if (
        isinstance(max_bytes, bool)
        or not isinstance(max_bytes, int)
        or max_bytes <= 0
        or max_bytes > MAX_READ_BYTES
    ):
        raise ValueError(f"max_bytes 必须在 1..{MAX_READ_BYTES} 之间")

    target = Path(path)
    try:
        handle = open(target, "rb")
    except FileNotFoundError:
        return "", cursor, 0, False

    with handle:
        size = handle.seek(0, os.SEEK_END)
        if cursor >= size:
            return "", size, size, False

        handle.seek(cursor)
        raw = handle.read(max_bytes)
        total = handle.seek(0, os.SEEK_END)

    if not raw:
        return "", cursor, total, False

    keep = _utf8_complete_prefix(raw)
    chunk = raw[:keep].decode("utf-8", errors="replace")
    return chunk, cursor + keep, total, keep < len(raw)


__all__ = [
    "MAX_READ_BYTES",
    "SpoolPaths",
    "SpoolUnavailableError",
    "ensure_spool_available",
    "job_spool_paths",
    "read_chunk",
    "safe_relative_ref",
]