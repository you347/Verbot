"""工具结果账本脱敏（2026-12-16，P1-5）。

背景
----
``tool_result_events`` / ``task_steps`` / 工作简报会把 shell stdout、文件正文、
网页正文原样入库；只要用户让 Agent 读一次 ``.env`` 或 shell 输出 token，
凭据就会明文落库、进入审计看板。

边界
----
- **只做入库前脱敏**：喂给模型的 ``ToolMessage`` 保持原文，否则读配置/排错任务会失真；
- 纯函数、零 IO、零依赖；只替换高置信度的凭据形态，宁可漏报也不把普通代码改坏；
- 日志脱敏另有 ``ensure_root_credential_redaction``，本模块不重复其职责。

形态覆盖
--------
1. PEM 私钥块（``-----BEGIN ... PRIVATE KEY-----``，跨行）；
2. 常见供应商 token：``sk-`` / ``AKIA`` / ``ghp_`` / ``xox?-`` / ``AIza`` / ``Bearer``；
3. 明确的凭据键值对：``password=`` / ``api_key:`` / ``secret=`` 等（保留键名，值替换）。
"""

from __future__ import annotations

import re
from typing import Final

REDACTED: Final[str] = "[REDACTED]"

#: PEM 私钥块（RSA/EC/OPENSSH/DSA/PGP；跨行匹配）
_PEM_RE: Final[re.Pattern[str]] = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
    r"[\s\S]*?"
    r"-----END (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
)

#: 供应商 token 形态（只认足够长的固定前缀，降低误伤）
_TOKEN_RES: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"),
)

#: 凭据键值对：保留 key 与分隔符，只替换 value（引号原样保留）
_KV_RE: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b("
    r"password|passwd|pwd|secret|client_secret|"
    r"api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|private[_-]?key"
    r")\b(\s*[:=]\s*)(['\"]?)([^\s'\"<>,;]{6,})(\3)"
)


def scrub_secrets(text: str, *, replacement: str = REDACTED) -> str:
    """把文本中高置信度的凭据替换为 ``[REDACTED]``；空/非字符串原样返回。"""
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    cleaned = _PEM_RE.sub(replacement, text)
    for pattern in _TOKEN_RES:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = _KV_RE.sub(
        lambda match: (
            f"{match.group(1)}{match.group(2)}{match.group(3)}"
            f"{replacement}{match.group(5)}"
        ),
        cleaned,
    )
    return cleaned


__all__ = ["REDACTED", "scrub_secrets"]
