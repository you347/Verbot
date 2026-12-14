"""app.context 内部的敏感文件策略与轻量密钥擦除（纯函数，无 IO）。

为什么单独一层
--------------
``rules.py`` 即使收到调用方显式传入的路径也必须拒绝读取 ``.env``/密钥材料；
``index.py`` 对敏感文件只保留元数据、不读内容，并对 ``head`` 预览做密钥擦除。
两层必须使用**同一套判定**，否则被一层过滤的文件可能从另一层泄漏出来。
本模块是 ``app.context`` 的内部实现细节，不属于对外公共 API。

边界
----
- 只用标准库，无第三方依赖、无网络、无文件 IO；
- 判定按文件名/相对路径（大小写不敏感），不读取文件内容；
- 擦除是**启发式**的，用于降低预览泄漏风险，不承诺覆盖所有密钥形态。
"""

from __future__ import annotations

import re

#: 整个目录都不允许进入索引/规则读取的目录名（小写比较）。
SENSITIVE_DIR_NAMES: frozenset[str] = frozenset({".ssh"})

#: 敏感文件名前缀（覆盖 ``.env``、``.env.local``、``credentials.json`` 等）。
_SENSITIVE_NAME_PREFIXES: tuple[str, ...] = (".env", "credentials", "secrets")

#: 敏感文件名后缀（卡 §4.2 固定清单）。
_SENSITIVE_NAME_SUFFIXES: tuple[str, ...] = (
    ".pem",
    ".key",
    ".p12",
    ".jks",
    ".sqlite",
    ".db",
)


def is_sensitive_filename(name: str) -> bool:
    """文件名是否为敏感文件（``.env*`` / ``*.pem`` / ``credentials*`` …）。"""
    lowered = (name or "").strip().lower()
    if not lowered:
        return False
    if lowered.startswith(_SENSITIVE_NAME_PREFIXES):
        return True
    return lowered.endswith(_SENSITIVE_NAME_SUFFIXES)


def is_sensitive_relpath(rel_path: str) -> bool:
    """相对路径是否命中敏感文件或敏感目录（``.ssh``）。"""
    parts = [
        part
        for part in str(rel_path).replace("\\", "/").split("/")
        if part not in ("", ".")
    ]
    if not parts:
        return False
    if any(part.lower() in SENSITIVE_DIR_NAMES for part in parts):
        return True
    return is_sensitive_filename(parts[-1])


# ---------------------------------------------------------------------------
# 密钥擦除（heuristic；只作用于 head 预览，不改原文件）
# ---------------------------------------------------------------------------

#: ``Bearer <token>`` 先处理，避免 ``authorization: Bearer xxx`` 只擦掉 Bearer。
_BEARER_RE = re.compile(r"(?i)\b(bearer)\s+([A-Za-z0-9._\-]{8,})")

#: ``api_key = "..."`` / ``token: ...`` 一类赋值。值至少 4 字符，降低误伤普通词。
_SECRET_ASSIGN_RE = re.compile(
    r"(?i)\b(api[_-]?key|apikey|access[_-]?key|secret|token|password|passwd|authorization)\b"
    r"(\s*[:=]\s*)(['\"]?)([^\s'\",;]{4,})\3"
)

#: 常见厂商 token 形状（只擦值，保留可读前缀）。
_TOKEN_SHAPE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-<redacted>"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}"), "AKIA<redacted>"),
    (re.compile(r"\bgh[psu]_[A-Za-z0-9]{16,}"), "gh_<redacted>"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "xox-<redacted>"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"),
        "<redacted-jwt>",
    ),
)


def scrub_secrets(text: str) -> str:
    """擦除文本中明显形态的密钥/token（启发式，幂等性不保证但重复调用安全）。"""
    if not text:
        return ""
    cleaned = _BEARER_RE.sub(r"\1 <redacted>", text)
    cleaned = _SECRET_ASSIGN_RE.sub(r"\1\2<redacted>", cleaned)
    for pattern, replacement in _TOKEN_SHAPE_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def looks_binary(raw: bytes) -> bool:
    """按前 4 KiB 判断字节流是否像二进制（NUL 或高比例控制字符）。"""
    sample = raw[:4096]
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    control = sum(1 for byte in sample if byte < 9 or 13 < byte < 32)
    return control / len(sample) > 0.30


__all__ = [
    "SENSITIVE_DIR_NAMES",
    "is_sensitive_filename",
    "is_sensitive_relpath",
    "looks_binary",
    "scrub_secrets",
]