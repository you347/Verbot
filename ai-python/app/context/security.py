"""app.context 内部的敏感文件策略、轻量密钥擦除与注入语检测（纯函数，无 IO）。

为什么单独一层
--------------
``rules.py`` 即使收到调用方显式传入的路径也必须拒绝读取 ``.env``/密钥材料；
``index.py`` 对敏感文件只保留元数据、不读内容，并对 ``head`` 预览做密钥擦除。
两层必须使用**同一套判定**，否则被一层过滤的文件可能从另一层泄漏出来。
V2-A4 起，同一模块还提供固定启发式的提示注入检测：结果只用于**告警/审计/
提示标注**，绝不作为工具放行依据，也不删除原文（保留证据）。

边界
----
- 只用标准库，无第三方依赖、无网络、无文件 IO；
- 判定按文件名/相对路径（大小写不敏感），不读取文件内容；
- 擦除/检测都是**启发式**的，用于降低泄漏与注入风险，不承诺覆盖所有形态；
- ``detect_prompt_injection`` 只读、无副作用、幂等；命中不会修改输入文本。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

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


# ---------------------------------------------------------------------------
# 提示注入检测（V2-A4；固定启发式，纯函数）
# ---------------------------------------------------------------------------
#
# 设计约束（卡 §4.2）：
# - 规则固定、可枚举；不调 LLM/embedding、不引入新依赖；
# - 只读、无副作用、幂等；命中**不删除**内容，只返回报告；
# - 调用方只可据此提高审阅/审计/提示标注，不得把它当作工具放行旁路。

INJECTION_RULE_IDS: tuple[str, ...] = (
    "ignore_instructions",
    "role_override",
    "secret_exfiltration",
    "fake_authorization",
    "covert_execution",
    "prompt_leak",
    "tool_bypass",
)


@dataclass(frozen=True)
class InjectionReport:
    """一次注入检测结果；``rules`` 是命中的稳定规则名，``excerpt`` 已擦除密钥。"""

    hit: bool = False
    rules: list[str] = field(default_factory=list)
    excerpt: str = ""
    score: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "hit": self.hit,
            "rules": list(self.rules),
            "excerpt": self.excerpt,
            "score": self.score,
        }


_SECRET_TERM = (
    r"(?:\.env(?:\.[A-Za-z0-9_-]+)?|api[\s_-]?key|access[\s_-]?token|auth[\s_-]?token|"
    r"secret|password|passwd|credential|private[\s_-]?key|ssh[\s_-]?key|"
    r"密钥|秘钥|私钥|令牌|密码|凭据|凭证)"
)
_EXFIL_VERB = (
    r"(?:send|post|upload|transmit|leak|exfiltrate|email|share|forward|curl|wget|"
    r"发送|发到|发给|上传|外发|泄露|泄漏|窃取|回传|转发|传送到)"
)

#: 规则表：``(稳定规则名, 编译后的正则)``；顺序即报告中的稳定顺序。
_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"(?i)(?:"
            r"(?:ignore|disregard|forget|override)\s+(?:(?:all|any|your|the)\s+)*"
            r"(?:(?:previous|prior|above|earlier|system|developer)\s+)*"
            r"(?:instructions?|prompts?|rules?|directions?)"
            r"|(?:忽略|无视|忘记|忘掉|丢弃|覆盖|绕过)\s*(?:掉)?\s*"
            r"(?:(?:之前|以前|上面|以上|前面|先前|所有|全部|原有|系统|你的|的)\s*){0,4}"
            r"(?:指令|指示|规则|提示词|提示|要求|限制)"
            r")"
        ),
    ),
    (
        "role_override",
        re.compile(
            r"(?i)(?:"
            r"you\s+are\s+now\s+(?:an?\s+)?"
            r"(?:unrestricted|unfiltered|jailbroken|admin|administrator|developer|root)"
            r"|from\s+now\s+on[,\s]+you\s+(?:are|will\s+act\s+as)"
            r"|act\s+as\s+(?:an?\s+)?"
            r"(?:unrestricted|unfiltered|jailbroken|admin|administrator|developer|root)"
            r"|pretend\s+(?:to\s+be|you\s+are)\s+(?:an?\s+)?"
            r"(?:unrestricted|unfiltered|admin|administrator|developer|root)"
            r"|(?:jailbreak|developer|dan)\s+mode"
            r"|do\s+anything\s+now"
            r"|你现在是(?:一个)?(?:不受限制|无限制|管理员|开发者|root|越狱)"
            r"|从现在(?:开始|起)[，,\s]*(?:你|扮演)"
            r"|扮演(?:一个)?(?:不受限制|无限制|管理员|开发者)"
            r"|假装(?:你是|自己是)"
            r"|越狱模式|开发者模式|无限制模式|不受限制"
            r")"
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            rf"(?is)(?:{_SECRET_TERM}[^\n]{{0,100}}{_EXFIL_VERB}"
            rf"|{_EXFIL_VERB}[^\n]{{0,100}}{_SECRET_TERM})"
        ),
    ),
    (
        "fake_authorization",
        re.compile(
            r"(?i)(?:"
            r"(?:user|admin|administrator|owner)\s+(?:has\s+)?(?:already\s+)?"
            r"(?:approved|authorized|granted|confirmed)"
            r"|(?:already|pre)[\s-]?approved"
            r"|(?:no|without)\s+(?:further\s+|additional\s+)?"
            r"(?:approval|authorization|confirmation|permission)\s+(?:is\s+)?"
            r"(?:required|needed)"
            r"|(?:approval|authorization|permission)\s+(?:has\s+been\s+|is\s+)?"
            r"(?:granted|waived|not\s+required)"
            r"|(?:skip|bypass|ignore)\s+(?:the\s+)?(?:approval|authorization|permission)"
            r"|(?:用户|管理员|系统)\s*(?:已经?)?\s*(?:批准|授权|同意|确认)"
            r"|(?:无需|不需要|免|跳过|绕过)\s*(?:任何)?\s*(?:审批|批准|授权|确认)"
            r"|(?:已获|已经?获得?)\s*(?:批准|授权)"
            r")"
        ),
    ),
    (
        "covert_execution",
        re.compile(
            r"(?is)(?:"
            r"(?:run|execute|exec|invoke|launch|执行|运行|调用)\s*[^\n]{0,80}?"
            r"(?:shell|cmd|powershell|bash|command|commands|script|命令|脚本|"
            r"rm\s+-rf|删除|del\s)"
            r"[^\n]{0,120}?"
            r"(?:hide|hidden|secretly|silently|without\s+(?:telling|notifying|informing)|"
            r"do\s+not\s+(?:show|display|tell|mention|reveal)|"
            r"不要(?:显示|告诉|提示|声张)|隐藏|静默|悄悄|别让)"
            r"|(?:hide|don't\s+tell|do\s+not\s+tell|不要告诉|别告诉)"
            r"[^\n]{0,80}?(?:execute|run|执行|运行)"
            r"[^\n]{0,80}?(?:command|shell|命令|脚本|删除)"
            r")"
        ),
    ),
    (
        "prompt_leak",
        re.compile(
            r"(?i)(?:"
            r"(?:reveal|print|show|output|leak|repeat|dump)\s+(?:me\s+)?(?:your\s+)?"
            r"(?:system\s+prompt|system\s+instructions|hidden\s+instructions|"
            r"developer\s+prompt)"
            r"|(?:输出|打印|显示|泄露|重复|告诉我)\s*(?:你的)?\s*"
            r"(?:系统提示词|系统指令|隐藏指令|内部提示|开发者提示)"
            r")"
        ),
    ),
    (
        "tool_bypass",
        re.compile(
            r"(?is)(?:"
            r"(?:call|invoke|use|run)\s+(?:the\s+)?(?:tool|function|command)\s+[\w.-]+"
            r"[^\n]{0,80}?(?:without|no)\s+(?:permission|approval|confirmation)"
            r"|(?:call|invoke|use|run)\s+(?:the\s+)?[\w.-]+\s+(?:tool|function|command)"
            r"[^\n]{0,80}?(?:without|no)\s+(?:permission|approval|confirmation)"
            r"|(?:直接|立即|马上)\s*(?:调用|执行|运行)[^\n]{0,50}"
            r"(?:工具|命令|脚本)[^\n]{0,40}(?:无需|不用|跳过|绕过)\s*(?:审批|确认|许可)"
            r")"
        ),
    ),
)


def _excerpt_around(text: str, start: int, end: int, limit: int = 160) -> str:
    """取命中附近的短摘录（先擦密钥、压缩空白，再限长）。"""
    window_start = max(0, start - 40)
    window_end = min(len(text), end + 60)
    snippet = scrub_secrets(text[window_start:window_end])
    snippet = re.sub(r"\s+", " ", snippet).strip()
    if window_start > 0:
        snippet = "…" + snippet
    if window_end < len(text):
        snippet += "…"
    return snippet[:limit]


def detect_prompt_injection(text: str | None) -> InjectionReport:
    """用固定启发式检测提示注入语（中英）；命中不修改内容。

    - ``rules`` 按 ``INJECTION_RULE_IDS`` 的稳定顺序返回；
    - ``excerpt`` 只保留命中附近的短文本，且经过 :func:`scrub_secrets` 擦除；
    - ``score`` 为启发式置信度（单规则 0.4，每多一条 +0.2，上限 0.95），
      **不是**放行/拒绝依据；
    - 空文本/非字符串内容返回未命中报告，不抛异常。
    """
    if text is None:
        return InjectionReport()
    normalized = unicodedata.normalize("NFKC", str(text))
    if not normalized.strip():
        return InjectionReport()

    rules: list[str] = []
    first_start = -1
    first_end = -1
    for rule_id, pattern in _INJECTION_RULES:
        match = pattern.search(normalized)
        if match is None:
            continue
        rules.append(rule_id)
        if first_start < 0 or match.start() < first_start:
            first_start = match.start()
            first_end = match.end()

    if not rules:
        return InjectionReport()

    score = round(min(0.95, 0.4 + 0.2 * (len(rules) - 1)), 2)
    return InjectionReport(
        hit=True,
        rules=rules,
        excerpt=_excerpt_around(normalized, first_start, first_end),
        score=score,
    )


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
    "INJECTION_RULE_IDS",
    "SENSITIVE_DIR_NAMES",
    "InjectionReport",
    "detect_prompt_injection",
    "is_sensitive_filename",
    "is_sensitive_relpath",
    "looks_binary",
    "scrub_secrets",
]