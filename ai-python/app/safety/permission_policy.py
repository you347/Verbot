"""权限策略纯核心（AG-3）：模式 + allow/ask/deny 规则 + 受保护路径 + 危险形态。

决策顺序（fail-closed）
------------------------
1. 显式 ``deny`` 规则 → deny；
2. 受保护路径 / 危险路径形态 → deny 或 ask（按策略）；
3. 显式 ``ask`` 规则 → ask；
4. 显式 ``allow`` 规则 → allow（高风险工具在非 danger 模式下升级为 ask）；
5. 模式默认；
6. 未知/无法解析 → deny。

纯函数
------
本模块只做字符串/枚举运算：不读文件、不读环境变量、不做网络或 LLM 调用。
工作区根、路径与 ``is_symlink`` 探测结果全部由调用方注入（见 AG-3 报告
的 G-A2 适配规格）。

与现有 guard 的关系
-------------------
本模块**不替代** ``sandbox_guard`` / ``tool_permission_request``。策略返回
``allow`` 只表示「策略层不再加限制」，调用方仍必须执行现有的阶段门禁、
路径白名单、文件类型/大小、SSRF、限流与高风险工具确认；策略只能收紧。
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field, replace
from enum import Enum
from types import MappingProxyType
from typing import Iterable, Mapping, Optional, Sequence


class PolicyError(ValueError):
    """非法策略配置（构造期抛出，不静默丢弃规则）。"""


class Mode(str, Enum):
    """用户可配权限模式；默认 ``workspace_write``，danger 永不隐式启用。"""

    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    AUTO = "auto"
    DANGER_FULL_ACCESS = "danger_full_access"


class Effect(str, Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class Capability(str, Enum):
    READ = "read"
    WRITE = "write"
    EXEC = "exec"
    NETWORK = "network"
    EXTERNAL = "external"


_EFFECT_RANK: Mapping[Effect, int] = {
    Effect.ALLOW: 0,
    Effect.ASK: 1,
    Effect.DENY: 2,
}

#: 权限模式强弱序（AG-3 枚举序，WB-10 / D7 复用）；``auto`` 对子 run 视为
#: ``workspace_write``，见 :func:`normalize_child_mode`。
MODE_RANK: Mapping[Mode, int] = {
    Mode.READ_ONLY: 0,
    Mode.WORKSPACE_WRITE: 1,
    Mode.AUTO: 2,
    Mode.DANGER_FULL_ACCESS: 3,
}

#: 内置工具 → 能力类别。新增工具必须由调用方通过 ``tool_capabilities`` 补分类，
#: 否则按未知工具 fail-closed 拒绝；不允许重分类内置工具。
DEFAULT_TOOL_CAPABILITIES: Mapping[str, Capability] = MappingProxyType(
    {
        "file_search": Capability.READ,
        "file_read": Capability.READ,
        "grep": Capability.READ,
        "code_search": Capability.READ,
        "file_write": Capability.WRITE,
        "file_edit": Capability.WRITE,
        "apply_patch": Capability.WRITE,
        # D1-1 Office 工具链：写入按 WRITE、读取按 READ（与 file_write/file_read 同口径）
        "office_docx_write": Capability.WRITE,
        "office_xlsx_write": Capability.WRITE,
        "office_read": Capability.READ,
        # WB-8 × WB-10 收口：delegate 会启动子 run（跨 Agent 执行），按 EXTERNAL 处理 ——
        # 默认 ask；headless 无审批人仍 deny。缺这一行时权限开启会把 delegate 当未知工具
        # fail-closed 拒绝，导致 manager-as-tools 在 ag_permission_enabled=true 下不可用。
        "delegate": Capability.EXTERNAL,
        "system_monitor": Capability.READ,
        "web_search": Capability.NETWORK,
        "web_scrape": Capability.NETWORK,
        "browser": Capability.NETWORK,
        "ask_user": Capability.READ,
        "todo": Capability.READ,
        # 桌宠动作只驱动前端浮窗（表情/气泡/位移），无文件、网络或执行副作用
        "pet_emote": Capability.READ,
        "pet_say": Capability.READ,
        "pet_move": Capability.READ,
        "kwey_search": Capability.READ,
        "kwey_read": Capability.READ,
        "kwey_write": Capability.EXTERNAL,
        "kwey_create": Capability.EXTERNAL,
        "kwey_append": Capability.EXTERNAL,
        "code_exec": Capability.EXEC,
        "shell_exec": Capability.EXEC,
        "daymind_query_schedule": Capability.READ,
        "daymind_due_reminders": Capability.READ,
        "daymind_create_task": Capability.EXTERNAL,
        "daymind_update_task": Capability.EXTERNAL,
        "daymind_delete_task": Capability.EXTERNAL,
        "daymind_create_habit": Capability.EXTERNAL,
        "daymind_check_habit": Capability.EXTERNAL,
        # CLC-R1：账本只读补账工具（只读、任务绑定、有界片段；与 file_read 同口径）
        "tool_result_read": Capability.READ,
    }
)

#: 与 ``orchestrator._HIGH_RISK_TOOLS`` 对齐（本卡禁止改 orchestrator）。
#: 非 danger 模式下，allow 规则不能把这些工具降为静默 allow。
HIGH_RISK_TOOLS: frozenset[str] = frozenset(
    {"shell_exec", "code_exec", "browser", "kwey_write", "kwey_create", "kwey_append"}
)

#: 这些工具的 ``path`` 参数是文件系统路径且必需；缺失时 fail-closed。
PATH_REQUIRED_TOOLS: frozenset[str] = frozenset(
    {
        "file_search",
        "file_read",
        "grep",
        "code_search",
        "file_write",
        "file_edit",
        "apply_patch",
        # D1-1：Office 读写与 file_write/file_read 同口径，路径缺失即拒绝
        "office_docx_write",
        "office_xlsx_write",
        "office_read",
    }
)

_WIN_DRIVE_RE = re.compile(r"^([A-Za-z]):(.*)$", re.DOTALL)

_RESERVED_DEVICE_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_SECRET_DIR_NAMES: frozenset[str] = frozenset({".ssh", ".aws", ".gnupg", ".kube"})
_VCS_DIR_NAMES: frozenset[str] = frozenset({".git", ".hg", ".svn"})
_SECRET_FILE_NAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".netrc",
        ".npmrc",
        ".pgpass",
        ".git-credentials",
        ".htpasswd",
        "credentials",
        "secrets",
        "secret",
    }
)
_SECRET_FILE_PREFIXES: tuple[str, ...] = (
    ".env",
    "credentials",
    "secrets",
    "secret.",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
)
_SECRET_FILE_SUFFIXES: tuple[str, ...] = (
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".ppk",
    ".kdbx",
)

_SHELL_STARTUP_NAMES: frozenset[str] = frozenset(
    {
        ".bashrc",
        ".bash_profile",
        ".bash_login",
        ".profile",
        ".zshrc",
        ".zprofile",
        ".zlogin",
        ".zshenv",
        "profile.ps1",
        "microsoft.powershell_profile.ps1",
    }
)

#: R-12P：工作区内 ``file_write`` 命中以下敏感路径时走 ASK（不是 DENY）。
#: 目的是保留可用性（产品可写工作区文件），同时让敏感写入必须经用户确认。
#: 路径必须位于工作区根内（``_Target.inside``），大小写不敏感（组件已 casefold）。
_ENV_FILE_PREFIX = ".env"
_GIT_DIR_NAME = ".git"
_SSH_DIR_NAME = ".ssh"
_SENSITIVE_WRITE_SUFFIXES: tuple[str, ...] = (".ps1", ".bat", ".cmd", ".sh")

_WIN_SYSTEM_FIRST_COMPONENTS: frozenset[str] = frozenset(
    {"windows", "program files", "program files (x86)", "programdata"}
)
_POSIX_SYSTEM_FIRST_COMPONENTS: frozenset[str] = frozenset(
    {
        "etc",
        "usr",
        "bin",
        "sbin",
        "boot",
        "dev",
        "proc",
        "sys",
        "system",
        "library",
        "private",
        "var",
    }
)

_PATH_ERROR_REASONS: Mapping[str, str] = MappingProxyType(
    {
        "empty_path": "拒绝空路径",
        "invalid_path": "拒绝非法路径类型",
        "nul_byte": "拒绝含 NUL 字节的路径",
        "unc": "拒绝 UNC 路径（\\\\server\\share）",
        "ads": "拒绝 NTFS 备用数据流（ADS）",
        "device_path": "拒绝设备/扩展路径（\\\\?\\ 或 \\\\.\\）",
        "dotdot": "拒绝 .. 路径穿越",
        "root_relative": "拒绝无盘符的单斜杠根相对路径",
        "drive_relative": "拒绝盘符相对路径（C:foo）",
        "reserved_name": "拒绝 Windows 保留设备名",
        "short_name": "拒绝 Windows 8.3 短名（无法纯函数展开，可能绕过受保护路径）",
        "invalid_segment": "拒绝非法路径段",
        "relative_without_root": "相对路径缺少可解析的工作区根",
        "relative_ambiguous": "相对路径在多个工作区根下含义不唯一",
        "path_required": "该工具需要文件系统路径，缺失时拒绝",
        "symlink": "拒绝符号链接/联接点等可指向链接（由调用方探测）",
    }
)


def _as_enum(enum_cls: type[Enum], value: object, field_name: str) -> Enum:
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        try:
            return enum_cls(value)
        except ValueError as exc:
            allowed = ", ".join(item.value for item in enum_cls)  # type: ignore[attr-defined]
            raise PolicyError(f"{field_name} 非法：{value!r}（允许 {allowed}）") from exc
    raise PolicyError(f"{field_name} 非法：{value!r}")


def normalize_child_mode(mode: object) -> Mode:
    """子 run 模式归一（WB-10 / D7）：``auto`` → ``workspace_write``，其余原样。

    Raises:
        PolicyError: 非法模式（调用方 fail-closed，不静默降级）。
    """
    normalized = _as_enum(Mode, mode, "mode")
    return Mode.WORKSPACE_WRITE if normalized is Mode.AUTO else normalized


def min_mode(*modes: object) -> Mode:
    """取最严模式（只收紧）：``min(父, 子 agent, 请求)``，``auto`` 先归一为 ``workspace_write``。

    空入参/None 视为未提供；全部缺省时返回 ``workspace_write``（AG-3 默认）。
    """
    normalized = [normalize_child_mode(mode) for mode in modes if mode is not None]
    if not normalized:
        return Mode.WORKSPACE_WRITE
    return min(normalized, key=lambda item: MODE_RANK[item])


def resolve_enforcement_mode(value: object) -> str:
    """归一 ``ag_permission_enforce_mode``（R-03 shadow helper）。

    只有显式 ``enforce`` 才返回 ``"enforce"``；空/缺省/非法值一律按 ``"shadow"``
    （只计算 + 记录，不改变控制流），与配置默认值一致。
    """
    return "enforce" if str(value or "").strip().lower() == "enforce" else "shadow"


def shadow_log_code(effect: object) -> Optional[str]:
    """shadow 模式下「本应拦截」的效果 → 日志代码（纯函数，不参与控制流）。

    - ``deny`` → ``policy_shadow_deny``（R-03 §3.2 验收日志标记）；
    - ``ask`` → ``policy_shadow_ask``（同样只记录，不弹面板）；
    - ``allow``/未知 → ``None``（无需记录）。
    """
    normalized = effect.value if isinstance(effect, Effect) else str(effect or "")
    if normalized == Effect.DENY.value:
        return "policy_shadow_deny"
    if normalized == Effect.ASK.value:
        return "policy_shadow_ask"
    return None


def missing_tool_capabilities(
    tools: Iterable[str],
    tool_capabilities: Optional[Mapping[str, Capability]] = None,
) -> list[str]:
    """返回未在 ``DEFAULT_TOOL_CAPABILITIES`` / 覆盖分类中登记的工具（升序去重）。

    纯函数：不读 registry、不读配置，工具名由调用方注入（B25-03 覆盖检查）。
    ``tool_capabilities`` 对应 ``PermissionPolicy.tool_capabilities``；MCP 工具由
    orchestrator 在构造策略时按 ``EXTERNAL`` 动态注入，传空即按未分类返回
    （fail-closed 口径，不会被误判为已覆盖）。

    Raises:
        PolicyError: ``tools`` 是单个字符串（会被误迭代成字符）或含非法工具名。
    """
    if isinstance(tools, str):
        raise PolicyError("tools 必须是工具名可迭代对象，不能是单个字符串")
    overrides = tool_capabilities if tool_capabilities is not None else {}
    if not isinstance(overrides, Mapping):
        raise PolicyError("tool_capabilities 必须是映射")
    classified = set(DEFAULT_TOOL_CAPABILITIES)
    classified.update(overrides.keys())
    missing: set[str] = set()
    for tool in tools:
        if not isinstance(tool, str) or not tool:
            raise PolicyError(f"工具名必须是非空字符串：{tool!r}")
        if tool not in classified:
            missing.add(tool)
    return sorted(missing)


def _validate_tool_pattern(tool: str) -> None:
    if not isinstance(tool, str) or not tool:
        raise PolicyError("规则 tool 不能为空")
    if any(ch.isspace() or ord(ch) < 32 for ch in tool):
        raise PolicyError(f"规则 tool 含空白/控制字符：{tool!r}")
    if "*" in tool and tool != "*":
        if tool.count("*") != 1 or not tool.endswith("*") or tool == "*":
            raise PolicyError(f"规则 tool 仅支持精确值或末尾单个 * 前缀：{tool!r}")


def _validate_tool_exact(tool: str) -> None:
    _validate_tool_pattern(tool)
    if "*" in tool:
        raise PolicyError(f"工具分类键不支持通配：{tool!r}")


def _validate_rule_path_shape(path: str) -> None:
    """规则/根路径的形态校验（通配符合法，但危险形态一律拒绝）。"""
    if not isinstance(path, str) or not path:
        raise PolicyError("规则 path 不能为空")
    if "\x00" in path:
        raise PolicyError("规则 path 含 NUL 字节")
    low = path.casefold()
    if low.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
        raise PolicyError(f"规则 path 不允许设备/扩展路径：{path!r}")
    if path.startswith(("\\\\", "//")):
        raise PolicyError(f"规则 path 不允许 UNC：{path!r}")
    if path.startswith("\\"):
        raise PolicyError(f"规则 path 不允许无盘符根相对路径：{path!r}")
    drive_match = _WIN_DRIVE_RE.match(path)
    rest = drive_match.group(2) if drive_match else path
    if any(segment == ".." for segment in re.split(r"[\\/]", rest)):
        raise PolicyError(f"规则 path 不允许 .. 穿越：{path!r}")
    if drive_match and ":" in rest:
        raise PolicyError(f"规则 path 不允许 ADS：{path!r}")


@dataclass(frozen=True)
class Rule:
    """allow / ask / deny 规则。

    指定多个维度时按 **AND** 匹配；至少指定一个维度。
    - ``tool``：精确 code、末尾 ``*`` 前缀（如 ``kwey_*``）或 ``*``；
    - ``capability``：按能力类别匹配；
    - ``path``：绝对 glob 或相对工作区根的 glob；``*`` 可跨分隔符，
      前缀匹配请使用 ``C:/ws/**`` 这类写法（大小写不敏感仅限 Windows 路径）。
    """

    effect: Effect
    rule_id: str = ""
    tool: Optional[str] = None
    capability: Optional[Capability] = None
    path: Optional[str] = None
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "effect", _as_enum(Effect, self.effect, "rule.effect"))
        if self.capability is not None:
            object.__setattr__(
                self,
                "capability",
                _as_enum(Capability, self.capability, "rule.capability"),
            )
        if self.tool is None and self.capability is None and self.path is None:
            raise PolicyError("规则至少需要 tool/capability/path 之一")
        if self.tool is not None:
            _validate_tool_pattern(self.tool)
        if self.path is not None:
            _validate_rule_path_shape(self.path)
        if self.rule_id and not isinstance(self.rule_id, str):
            raise PolicyError("rule_id 必须是字符串")


@dataclass(frozen=True)
class ProtectedPathRule:
    """自定义受保护路径。``effect=allow`` 只允许在 danger + 显式 opt-in 下使用。"""

    pattern: str
    effect: Effect = Effect.DENY
    rule_id: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "effect", _as_enum(Effect, self.effect, "protected.effect"))
        _validate_rule_path_shape(self.pattern)
        if self.rule_id and not isinstance(self.rule_id, str):
            raise PolicyError("protected rule_id 必须是字符串")


@dataclass(frozen=True)
class PermissionRequest:
    """一次工具调用的策略输入。

    - ``path``：仅文件系统路径（file_* 的 path、shell_exec 的 cwd 等）；
      URL、Kwey vault 相对路径不要传入。
    - ``is_symlink``：调用方对规范化路径做 ``is_symlink``/junction 探测的结果；
      纯函数无法自行读盘，探测失败时调用方应直接拒绝。
    """

    tool: str
    path: Optional[str] = None
    is_symlink: bool = False


@dataclass(frozen=True)
class Decision:
    """策略决策。``matched`` 记录命中的规则/检查标签，供审计与解释。"""

    effect: Effect
    reason: str
    rule_id: Optional[str] = None
    matched: tuple[str, ...] = ()
    normalized_path: Optional[str] = None


@dataclass(frozen=True)
class _Root:
    style: str
    parts: tuple[str, ...]
    canonical: str


@dataclass(frozen=True)
class _Target:
    style: str
    parts: tuple[str, ...]
    canonical: str
    match_key: str
    inside: bool


@dataclass(frozen=True)
class _CompiledRule:
    rule: Rule
    rule_id: str
    path_pattern: Optional[str]
    path_style: Optional[str]


@dataclass(frozen=True)
class _CompiledProtected:
    rule: ProtectedPathRule
    rule_id: str
    path_pattern: str
    path_style: str


def _build_target(style: str, drive: Optional[str], rest: str) -> tuple[Optional[_Target], Optional[str]]:
    raw_segments = re.split(r"[\\/]+", rest)
    if any(segment == ".." for segment in raw_segments):
        return None, "dotdot"

    segments: list[str] = []
    for segment in raw_segments:
        if segment in ("", "."):
            continue
        if style == "win":
            # Windows 会忽略段尾的点与空格：先规范化，防止 ``.env.`` 绕过保护。
            raw_segment = segment
            segment = segment.rstrip(" .")
            if not segment:
                # ``.. `` / ``...`` 被整体剥离为空：本质是穿越段，按 dotdot 审计。
                return None, "dotdot" if ".." in raw_segment else "invalid_segment"
            # 段尾空格/点剥离后可能才暴露 ``..``（如 ``.. ``），必须二次判定。
            if segment == "..":
                return None, "dotdot"
            # 8.3 短名（PROGRA~1）需要读盘才能展开；纯策略无法确认它指向哪里，
            # 直接 fail-closed，避免绕过系统目录/受保护路径识别。
            if re.search(r"~\d", segment):
                return None, "short_name"
            base_name = segment.split(".", 1)[0].upper()
            if base_name in _RESERVED_DEVICE_NAMES:
                return None, "reserved_name"
        segments.append(segment)

    if style == "win":
        if drive is None:
            return None, "invalid_path"
        parts = (drive,) + tuple(segments)
        canonical = drive + ":\\" + "\\".join(segments)
    else:
        parts = tuple(segments)
        canonical = "/" + "/".join(segments)

    match_key = canonical.replace("\\", "/")
    if style == "win":
        match_key = match_key.casefold()
    return (
        _Target(style=style, parts=parts, canonical=canonical, match_key=match_key, inside=False),
        None,
    )


def _parse_absolute(raw: str) -> tuple[Optional[_Target], Optional[str]]:
    if not isinstance(raw, str) or not raw:
        return None, "invalid_path"
    if "\x00" in raw:
        return None, "nul_byte"
    low = raw.casefold()
    if low.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
        return None, "device_path"
    if raw.startswith(("\\\\", "//")):
        return None, "unc"
    drive_match = _WIN_DRIVE_RE.match(raw)
    if drive_match:
        drive = drive_match.group(1).upper()
        rest = drive_match.group(2)
        if not rest or rest[0] not in "\\/":
            return None, "drive_relative"
        if ":" in rest:
            return None, "ads"
        return _build_target("win", drive, rest)
    if raw.startswith("\\"):
        return None, "root_relative"
    if raw.startswith("/"):
        return _build_target("posix", None, raw[1:])
    return None, "invalid_path"


def _within(parts: Sequence[str], root_parts: Sequence[str], style: str) -> bool:
    """按路径分量判断包含关系（不是裸字符串前缀）。"""
    if style == "win":
        if not parts or not root_parts:
            return False
        if parts[0].casefold() != root_parts[0].casefold():
            return False
        child = tuple(part.casefold() for part in parts[1:])
        root = tuple(part.casefold() for part in root_parts[1:])
    else:
        child = tuple(parts)
        root = tuple(root_parts)
    return child[: len(root)] == root


def _mark_inside(target: _Target, roots: Sequence[_Root]) -> _Target:
    inside = any(
        root.style == target.style and _within(target.parts, root.parts, target.style)
        for root in roots
    )
    return replace(target, inside=inside)


def _normalize_target(raw: object, roots: Sequence[_Root]) -> tuple[Optional[_Target], Optional[str]]:
    if not isinstance(raw, str):
        return None, "invalid_path"
    if raw == "":
        return None, "empty_path"
    if "\x00" in raw:
        return None, "nul_byte"
    low = raw.casefold()
    if low.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")):
        return None, "device_path"
    if raw.startswith(("\\\\", "//")):
        return None, "unc"
    drive_match = _WIN_DRIVE_RE.match(raw)
    if drive_match:
        drive = drive_match.group(1).upper()
        rest = drive_match.group(2)
        if not rest or rest[0] not in "\\/":
            return None, "drive_relative"
        if ":" in rest:
            return None, "ads"
        target, error = _build_target("win", drive, rest)
        return (None, error) if error else (_mark_inside(target, roots), None)

    if raw.startswith("\\"):
        return None, "root_relative"

    if raw.startswith("/"):
        # Windows 应用里单斜杠路径语义不唯一（当前盘根相对）；只有纯 POSIX
        # 工作区根时才按 POSIX 绝对路径处理，否则 fail-closed。
        has_posix = any(root.style == "posix" for root in roots)
        has_win = any(root.style == "win" for root in roots)
        if not has_posix or has_win:
            return None, "root_relative"
        target, error = _build_target("posix", None, raw[1:])
        return (None, error) if error else (_mark_inside(target, roots), None)

    if not roots:
        return None, "relative_without_root"
    if len(roots) != 1:
        return None, "relative_ambiguous"
    root = roots[0]
    separator = "\\" if root.style == "win" else "/"
    joined = root.canonical + ("" if root.canonical.endswith(separator) else separator) + raw
    target, error = _parse_absolute(joined)
    return (None, error) if error else (_mark_inside(target, roots), None)


def _normalize_root(raw: object) -> _Root:
    if not isinstance(raw, str) or not raw:
        raise PolicyError("工作区根必须是非空字符串")
    _validate_rule_path_shape(raw)
    drive_match = _WIN_DRIVE_RE.match(raw)
    if drive_match:
        drive = drive_match.group(1).upper()
        rest = drive_match.group(2)
        if not rest or rest[0] not in "\\/":
            raise PolicyError(f"工作区根不允许盘符相对路径：{raw!r}")
        if ":" in rest:
            raise PolicyError(f"工作区根不允许 ADS：{raw!r}")
        target, error = _build_target("win", drive, rest)
    elif raw.startswith("/"):
        target, error = _build_target("posix", None, raw[1:])
    else:
        raise PolicyError(f"工作区根必须是绝对路径：{raw!r}")
    if error or target is None:
        raise PolicyError(f"工作区根非法（{error}）：{raw!r}")
    return _Root(style=target.style, parts=target.parts, canonical=target.canonical)


def _dedupe_roots(roots: Sequence[_Root]) -> tuple[_Root, ...]:
    deduped: list[_Root] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for root in roots:
        key = (
            root.style,
            tuple(part.casefold() for part in root.parts)
            if root.style == "win"
            else tuple(root.parts),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(root)
    return tuple(deduped)


def _compile_path_pattern(pattern: str, roots: Sequence[_Root]) -> tuple[str, str]:
    _validate_rule_path_shape(pattern)
    drive_match = _WIN_DRIVE_RE.match(pattern)
    if drive_match:
        style = "win"
        drive = drive_match.group(1).upper()
        rest = drive_match.group(2)
        if not rest or rest[0] not in "\\/":
            raise PolicyError(f"规则 path 不允许盘符相对路径：{pattern!r}")
        if ":" in rest:
            raise PolicyError(f"规则 path 不允许 ADS：{pattern!r}")
        segments = [
            segment
            for segment in re.split(r"[\\/]+", rest)
            if segment not in ("", ".")
        ]
        canonical = drive + ":\\" + "\\".join(segments)
    elif pattern.startswith("/"):
        has_posix = any(root.style == "posix" for root in roots)
        has_win = any(root.style == "win" for root in roots)
        if not has_posix or has_win:
            raise PolicyError(
                f"单斜杠规则 path 需要且仅需要 POSIX 工作区根：{pattern!r}"
            )
        style = "posix"
        segments = [
            segment
            for segment in re.split(r"[\\/]+", pattern[1:])
            if segment not in ("", ".")
        ]
        canonical = "/" + "/".join(segments)
    else:
        if len(roots) != 1:
            raise PolicyError(
                f"相对规则 path 需要唯一工作区根：{pattern!r}"
            )
        root = roots[0]
        separator = "\\" if root.style == "win" else "/"
        joined = root.canonical + (
            "" if root.canonical.endswith(separator) else separator
        ) + pattern
        return _compile_path_pattern(joined, roots)

    match_key = canonical.replace("\\", "/")
    if style == "win":
        match_key = match_key.casefold()
    return match_key, style


def _compile_layer(
    layer: str,
    rules: Sequence[Rule],
    expected: Effect,
    roots: Sequence[_Root],
    seen_ids: set[str],
) -> tuple[_CompiledRule, ...]:
    compiled: list[_CompiledRule] = []
    for index, rule in enumerate(rules):
        if not isinstance(rule, Rule):
            raise PolicyError(f"{layer} 规则类型非法：{type(rule).__name__}")
        if rule.effect is not expected:
            raise PolicyError(
                f"{layer} 层出现 {rule.effect.value} 规则（effect 与层不一致）"
            )
        rule_id = rule.rule_id or f"{layer}[{index}]"
        if rule_id in seen_ids:
            raise PolicyError(f"重复 rule_id：{rule_id!r}")
        seen_ids.add(rule_id)
        path_pattern = None
        path_style = None
        if rule.path is not None:
            path_pattern, path_style = _compile_path_pattern(rule.path, roots)
        compiled.append(
            _CompiledRule(
                rule=rule,
                rule_id=rule_id,
                path_pattern=path_pattern,
                path_style=path_style,
            )
        )
    return tuple(compiled)


def _compile_protected(
    rules: Sequence[ProtectedPathRule],
    roots: Sequence[_Root],
    seen_ids: set[str],
    mode: Mode,
    allow_protected_in_danger: bool,
) -> tuple[_CompiledProtected, ...]:
    compiled: list[_CompiledProtected] = []
    for index, rule in enumerate(rules):
        if not isinstance(rule, ProtectedPathRule):
            raise PolicyError(
                f"受保护路径规则类型非法：{type(rule).__name__}"
            )
        if rule.effect is Effect.ALLOW and not (
            mode is Mode.DANGER_FULL_ACCESS and allow_protected_in_danger
        ):
            raise PolicyError(
                "受保护路径 allow 仅在 danger_full_access + "
                "allow_protected_in_danger=True 时可用"
            )
        rule_id = rule.rule_id or f"protected[{index}]"
        if rule_id.startswith("builtin:"):
            raise PolicyError("受保护路径 rule_id 不允许使用内置前缀 builtin:")
        if rule_id in seen_ids:
            raise PolicyError(f"重复 rule_id：{rule_id!r}")
        seen_ids.add(rule_id)
        path_pattern, path_style = _compile_path_pattern(rule.pattern, roots)
        compiled.append(
            _CompiledProtected(
                rule=rule,
                rule_id=rule_id,
                path_pattern=path_pattern,
                path_style=path_style,
            )
        )
    return tuple(compiled)


def _freeze_tool_capabilities(
    overrides: Mapping[str, Capability],
) -> Mapping[str, Capability]:
    if overrides is None:
        return MappingProxyType({})
    if not isinstance(overrides, Mapping):
        raise PolicyError("tool_capabilities 必须是映射")
    frozen: dict[str, Capability] = {}
    for tool, capability in overrides.items():
        _validate_tool_exact(tool)
        if tool in DEFAULT_TOOL_CAPABILITIES:
            raise PolicyError(f"不允许重分类内置工具：{tool!r}")
        frozen[tool] = _as_enum(Capability, capability, "tool_capabilities")
    return MappingProxyType(frozen)


@dataclass(frozen=True)
class PermissionPolicy:
    """不可变策略配置；构造期校验非法规则（不静默）。"""

    mode: Mode = Mode.WORKSPACE_WRITE
    allow: tuple[Rule, ...] = ()
    ask: tuple[Rule, ...] = ()
    deny: tuple[Rule, ...] = ()
    protected_paths: tuple[ProtectedPathRule, ...] = ()
    workspace_roots: tuple[str, ...] = ()
    tool_capabilities: Mapping[str, Capability] = field(default_factory=dict)
    danger_acknowledged: bool = False
    allow_protected_in_danger: bool = False

    _roots: tuple[_Root, ...] = field(default=(), init=False, repr=False, compare=False)
    _compiled_allow: tuple[_CompiledRule, ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    _compiled_ask: tuple[_CompiledRule, ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    _compiled_deny: tuple[_CompiledRule, ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    _compiled_protected: tuple[_CompiledProtected, ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    _capabilities: Mapping[str, Capability] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        mode = _as_enum(Mode, self.mode, "mode")
        object.__setattr__(self, "mode", mode)

        allow = tuple(self.allow)
        ask = tuple(self.ask)
        deny = tuple(self.deny)
        protected = tuple(self.protected_paths)
        workspace_roots = tuple(self.workspace_roots)
        object.__setattr__(self, "allow", allow)
        object.__setattr__(self, "ask", ask)
        object.__setattr__(self, "deny", deny)
        object.__setattr__(self, "protected_paths", protected)
        object.__setattr__(self, "workspace_roots", workspace_roots)

        if not isinstance(self.danger_acknowledged, bool):
            raise PolicyError("danger_acknowledged 必须是布尔值")
        if not isinstance(self.allow_protected_in_danger, bool):
            raise PolicyError("allow_protected_in_danger 必须是布尔值")
        if mode is Mode.DANGER_FULL_ACCESS and not self.danger_acknowledged:
            raise PolicyError(
                "danger_full_access 必须显式确认（danger_acknowledged=True）"
            )
        if self.allow_protected_in_danger and not (
            mode is Mode.DANGER_FULL_ACCESS and self.danger_acknowledged
        ):
            raise PolicyError(
                "allow_protected_in_danger 仅可与已确认的 danger_full_access 同用"
            )

        roots = _dedupe_roots(tuple(_normalize_root(root) for root in workspace_roots))
        object.__setattr__(self, "_roots", roots)
        object.__setattr__(
            self,
            "_capabilities",
            _freeze_tool_capabilities(self.tool_capabilities),
        )

        seen_ids: set[str] = set()
        object.__setattr__(
            self, "_compiled_allow", _compile_layer("allow", allow, Effect.ALLOW, roots, seen_ids)
        )
        object.__setattr__(
            self, "_compiled_ask", _compile_layer("ask", ask, Effect.ASK, roots, seen_ids)
        )
        object.__setattr__(
            self, "_compiled_deny", _compile_layer("deny", deny, Effect.DENY, roots, seen_ids)
        )
        object.__setattr__(
            self,
            "_compiled_protected",
            _compile_protected(
                protected,
                roots,
                seen_ids,
                mode,
                self.allow_protected_in_danger,
            ),
        )


def _capability_for(policy: PermissionPolicy, tool: str) -> Optional[Capability]:
    override = policy._capabilities.get(tool)
    if override is not None:
        return override
    return DEFAULT_TOOL_CAPABILITIES.get(tool)


def _tool_matches(pattern: str, tool: str) -> bool:
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return tool.startswith(pattern[:-1])
    return tool == pattern


def _rule_matches(
    compiled: _CompiledRule,
    tool: str,
    capability: Capability,
    target: Optional[_Target],
) -> bool:
    rule = compiled.rule
    if rule.tool is not None and not _tool_matches(rule.tool, tool):
        return False
    if rule.capability is not None and rule.capability is not capability:
        return False
    if rule.path is not None:
        if target is None or compiled.path_pattern is None:
            return False
        if not fnmatch.fnmatchcase(target.match_key, compiled.path_pattern):
            return False
    return True


def _first_match(
    compiled_rules: Sequence[_CompiledRule],
    tool: str,
    capability: Capability,
    target: Optional[_Target],
) -> Optional[_CompiledRule]:
    for compiled in compiled_rules:
        if _rule_matches(compiled, tool, capability, target):
            return compiled
    return None


def _rule_reason(compiled: _CompiledRule, tool: str, capability: Capability) -> str:
    if compiled.rule.reason:
        return compiled.rule.reason
    return f"命中规则 {compiled.rule_id}（tool={tool}, capability={capability.value}）"


def _secret_basename(base_name: str) -> bool:
    if base_name in _SECRET_FILE_NAMES:
        return True
    if base_name.startswith(_SECRET_FILE_PREFIXES):
        return True
    return base_name.endswith(_SECRET_FILE_SUFFIXES)


def _sensitive_workspace_write_hit(
    target: _Target,
    capability: Capability,
    components: Sequence[str],
    base_name: str,
) -> Optional[tuple[str, str]]:
    """R-12P：工作区内 WRITE 命中敏感路径 → ``(rule_id, reason)``（调用方转 ASK）。

    仅 WRITE 能力且 ``target.inside`` 生效；工作区外、读请求仍走既有受保护路径规则
    （密钥/VCS 读取保持 DENY）。``components`` 已 casefold，后缀判断大小写不敏感。
    """
    if capability is not Capability.WRITE or not target.inside:
        return None
    if base_name.startswith(_ENV_FILE_PREFIX):
        return ("builtin:env_file", "环境变量文件（工作区内写入需确认）")
    if any(component == _GIT_DIR_NAME for component in components):
        return ("builtin:git_dir", "版本库元数据（工作区内写入需确认）")
    if any(component == _SSH_DIR_NAME for component in components):
        return ("builtin:ssh_dir", ".ssh 目录（工作区内写入需确认）")
    if base_name.endswith(_SENSITIVE_WRITE_SUFFIXES):
        return ("builtin:script", "可执行脚本（工作区内写入需确认）")
    return None


def _builtin_protected_hits(
    policy: PermissionPolicy,
    target: _Target,
    capability: Capability,
) -> list[tuple[str, Effect, str]]:
    components = target.parts[1:] if target.style == "win" else target.parts
    lowered = tuple(component.casefold() for component in components)
    base_name = lowered[-1] if lowered else ""
    override = (
        Effect.ALLOW
        if policy.mode is Mode.DANGER_FULL_ACCESS and policy.allow_protected_in_danger
        else None
    )

    def with_override(default: Effect) -> Effect:
        return override if override is not None else default

    hits: list[tuple[str, Effect, str]] = []

    # R-12P：工作区内写入敏感路径 → ASK（不是 DENY）。命中后不再叠加同族的
    # 密钥/VCS DENY 命中（如 ``.ssh/id_rsa`` 按卡面归入 ``.ssh/`` ASK）；
    # 系统目录、shell 启动文件等其它受保护命中仍照常参与 strongest 计算。
    sensitive_write = _sensitive_workspace_write_hit(
        target, capability, lowered, base_name
    )
    if sensitive_write is not None:
        rule_id, reason = sensitive_write
        hits.append((rule_id, with_override(Effect.ASK), reason))
    else:
        if any(component in _SECRET_DIR_NAMES for component in lowered) or _secret_basename(
            base_name
        ):
            hits.append(("builtin:secret", with_override(Effect.DENY), "密钥/凭据文件"))

        if any(component in _VCS_DIR_NAMES for component in lowered):
            hits.append(("builtin:vcs", with_override(Effect.DENY), "版本库元数据"))

    is_system = False
    if lowered:
        if target.style == "win":
            is_system = lowered[0] in _WIN_SYSTEM_FIRST_COMPONENTS
        else:
            is_system = lowered[0] in _POSIX_SYSTEM_FIRST_COMPONENTS
    if is_system:
        default = Effect.ASK if capability is Capability.READ else Effect.DENY
        hits.append(("builtin:system", with_override(default), "系统目录"))

    is_shell_startup = base_name in _SHELL_STARTUP_NAMES or (
        base_name == "config.fish" and ".config" in lowered and "fish" in lowered
    )
    if is_shell_startup:
        hits.append(("builtin:shell_startup", with_override(Effect.ASK), "shell 启动文件"))

    return hits


def _protected_decision(
    policy: PermissionPolicy,
    target: _Target,
    capability: Capability,
) -> Optional[Decision]:
    hits = _builtin_protected_hits(policy, target, capability)
    for compiled in policy._compiled_protected:
        if compiled.path_style != target.style:
            continue
        if fnmatch.fnmatchcase(target.match_key, compiled.path_pattern):
            hits.append(
                (
                    compiled.rule_id,
                    compiled.rule.effect,
                    compiled.rule.reason or "自定义受保护路径",
                )
            )
    if not hits:
        return None
    hits.sort(key=lambda hit: -_EFFECT_RANK[hit[1]])
    strongest_effect, strongest_rule, strongest_reason = (
        hits[0][1],
        hits[0][0],
        hits[0][2],
    )
    if strongest_effect is Effect.ALLOW:
        return None
    matched = tuple(hit[0] for hit in hits)
    # 受保护检查先于 ask/allow，但不得比模式默认更宽松（例如 read_only 下
    # 系统目录读取仍应是 deny，而不是 protected 的 ask）。
    mode_effect = _mode_default(policy.mode, capability, target)
    effect = strongest_effect
    if _EFFECT_RANK[mode_effect] > _EFFECT_RANK[effect]:
        effect = mode_effect
        matched = matched + (f"mode:{policy.mode.value}",)
    return Decision(
        effect=effect,
        reason=f"受保护路径：{strongest_reason}",
        rule_id=strongest_rule,
        matched=matched,
        normalized_path=target.canonical,
    )


def _mode_default(mode: Mode, capability: Capability, target: Optional[_Target]) -> Effect:
    has_path = target is not None
    inside = target.inside if target is not None else False

    if mode is Mode.READ_ONLY:
        if capability is Capability.READ:
            return Effect.ALLOW if (not has_path or inside) else Effect.DENY
        return Effect.DENY

    if mode is Mode.WORKSPACE_WRITE:
        if capability is Capability.READ:
            return Effect.ALLOW if (not has_path or inside) else Effect.ASK
        if capability is Capability.WRITE:
            if not has_path:
                return Effect.DENY
            return Effect.ALLOW if inside else Effect.ASK
        return Effect.ASK

    if mode is Mode.AUTO:
        if capability in (Capability.READ, Capability.WRITE):
            return Effect.ALLOW if (not has_path or inside) else Effect.ASK
        return Effect.ASK

    if mode is Mode.DANGER_FULL_ACCESS:
        return Effect.ALLOW

    return Effect.DENY


def _mode_reason(
    mode: Mode,
    capability: Capability,
    target: Optional[_Target],
    effect: Effect,
) -> str:
    if target is None:
        location = "无文件系统路径"
    else:
        location = "工作区内" if target.inside else "工作区外"
    return (
        f"模式 {mode.value} 的默认结果：{effect.value}"
        f"（capability={capability.value}, {location}）"
    )


def decide(request: PermissionRequest, policy: PermissionPolicy) -> Decision:
    """对一次工具调用给出 allow / ask / deny（纯函数，永不抛策略性异常）。"""
    if not isinstance(policy, PermissionPolicy):
        raise TypeError("policy 必须是 PermissionPolicy")
    if not isinstance(request, PermissionRequest):
        return Decision(
            effect=Effect.DENY,
            reason="非法请求对象，按 fail-closed 拒绝",
            matched=("request:invalid",),
        )
    if not isinstance(request.tool, str) or not request.tool:
        return Decision(
            effect=Effect.DENY,
            reason="工具名为空或类型非法，按 fail-closed 拒绝",
            matched=("request:invalid_tool",),
        )
    if request.path is not None and not isinstance(request.path, str):
        return Decision(
            effect=Effect.DENY,
            reason="路径类型非法，按 fail-closed 拒绝",
            matched=("request:invalid_path",),
        )
    if not isinstance(request.is_symlink, bool):
        return Decision(
            effect=Effect.DENY,
            reason="is_symlink 必须是布尔值，按 fail-closed 拒绝",
            matched=("request:invalid_symlink_flag",),
        )

    capability = _capability_for(policy, request.tool)
    if capability is None:
        return Decision(
            effect=Effect.DENY,
            reason=f"未知工具 {request.tool!r} 无能力分类，按 fail-closed 拒绝",
            matched=("capability:unknown",),
        )

    path_error: Optional[str] = None
    target: Optional[_Target] = None
    if request.is_symlink:
        path_error = "symlink"
    elif request.path is None:
        if request.tool in PATH_REQUIRED_TOOLS or capability is Capability.WRITE:
            path_error = "path_required"
    else:
        target, path_error = _normalize_target(request.path, policy._roots)

    normalized_path = target.canonical if target is not None else None

    # 1. 显式 deny 永远优先（路径危险时仍允许 tool/capability 维度的 deny 命中）。
    deny_hit = _first_match(policy._compiled_deny, request.tool, capability, target)
    if deny_hit is not None:
        return Decision(
            effect=Effect.DENY,
            reason=_rule_reason(deny_hit, request.tool, capability),
            rule_id=deny_hit.rule_id,
            matched=("rule:deny",),
            normalized_path=normalized_path,
        )

    # 2. 危险形态 / 缺失必需路径：结构性问题一律拒绝，allow 规则不可覆盖。
    if path_error is not None:
        return Decision(
            effect=Effect.DENY,
            reason=_PATH_ERROR_REASONS.get(path_error, f"路径非法（{path_error}）"),
            matched=(f"path:{path_error}",),
            normalized_path=None,
        )

    # 3. 受保护路径（内置 + 自定义）先于 ask/allow。
    if target is not None:
        protected = _protected_decision(policy, target, capability)
        if protected is not None:
            return protected

    # 4. 显式 ask。
    ask_hit = _first_match(policy._compiled_ask, request.tool, capability, target)
    if ask_hit is not None:
        return Decision(
            effect=Effect.ASK,
            reason=_rule_reason(ask_hit, request.tool, capability),
            rule_id=ask_hit.rule_id,
            matched=("rule:ask",),
            normalized_path=normalized_path,
        )

    # 5. 显式 allow；高风险工具在非 danger 模式下不得被静默放行。
    allow_hit = _first_match(policy._compiled_allow, request.tool, capability, target)
    if allow_hit is not None:
        reason = _rule_reason(allow_hit, request.tool, capability)
        matched: tuple[str, ...] = ("rule:allow",)
        effect = Effect.ALLOW
        if policy.mode is not Mode.DANGER_FULL_ACCESS and (
            capability is Capability.EXEC or request.tool in HIGH_RISK_TOOLS
        ):
            effect = Effect.ASK
            matched = ("rule:allow", "floor:high_risk")
            reason = (
                f"高风险工具在 {policy.mode.value} 下不可被 allow 规则静默放行，"
                "需要用户确认"
            )
        return Decision(
            effect=effect,
            reason=reason,
            rule_id=allow_hit.rule_id,
            matched=matched,
            normalized_path=normalized_path,
        )

    # 6. 模式默认。
    effect = _mode_default(policy.mode, capability, target)
    return Decision(
        effect=effect,
        reason=_mode_reason(policy.mode, capability, target, effect),
        matched=(f"mode:{policy.mode.value}",),
        normalized_path=normalized_path,
    )


__all__ = [
    "Capability",
    "DEFAULT_TOOL_CAPABILITIES",
    "Decision",
    "Effect",
    "HIGH_RISK_TOOLS",
    "MODE_RANK",
    "Mode",
    "PATH_REQUIRED_TOOLS",
    "PermissionPolicy",
    "PermissionRequest",
    "PolicyError",
    "ProtectedPathRule",
    "Rule",
    "decide",
    "min_mode",
    "missing_tool_capabilities",
    "normalize_child_mode",
    "resolve_enforcement_mode",
    "shadow_log_code",
]