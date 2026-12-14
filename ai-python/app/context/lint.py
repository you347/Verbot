"""CLC Context Lint：只读上下文诊断（首版影子运行）。

定位
----
把「预算超限、静态/动态混排、坐标丢失、交接缺失、重复调用」从人工读日志
变成可重复的诊断码。**只消费结构，不读正文、不发起网络、不写业务表**
（依据 ``doc/电子规划/ag/design/CLC-R1-升级修复/04-Context-Lint与评测门禁.md`` §2/§3）。

首版实现的诊断码（严重度是 Verbot 自己的，不照抄外部编号）
------------------------------------------------------------
================  ====  =================================================
码                级别  触发条件
================  ====  =================================================
``CLC-002``       P1    负债比 ``d >= warn_ratio`` 连续 ≥2 步
``CLC-003``       P2    向量同步存在 pending/inflight 超时或 dead>0
``CLC-005``       P1    manifest 总字符超预算且未滑出/压缩
``CLC-006``       P1    单条 tool 分区超限且没有账本坐标
``CLC-008``       P1    恢复任务缺少 latest handoff
``CLC-009``       P2    head 分区混入 memory/task/history/tool 动态来源
``CLC-010``       P1    open_omissions 无 ledger_ref 却有省略字符
``CLC-011``       P2    同一 run 内 ``(tool, args_hash)`` 重复 ≥3 次
``CLC-013``       P2    已含压缩标记的输入被再次压缩
``CLC-016``       P0    删除同步 dead 且原记忆仍可召回
================  ====  =================================================

首版**不实现** ``CLC-001/004/007/012/014/015``（当前没有稳定契约锚点、冲突账本、
负面记忆注入、目标漂移评分器或护栏预算结构），见 :data:`DEFERRED_CODES`；
不为了凑齐编号而伪造检测。

运行模式
--------
- ``off``：零检测，直接返回空结果；
- ``shadow``（默认）：计算 finding，不改变 prompt；
- ``warn``：同 shadow，另通过 :attr:`LintReport.warning_codes` 暴露短码；
- ``block``：仅当 finding.code 在 ``block_codes`` 且 severity 为 P0/P1 时，
  :func:`raise_if_blocked` 抛 :class:`ContextLintBlocked`（LLM 调用前，由 W1 接线）。

本模块不 import ``ledger`` / ``recipe`` / ``handoff`` / ``memory``，全部入参用
Mapping / 属性访问的 duck typing；这些模块尚在并行 Lane 时也能独立测试。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

__all__ = [
    "CODE_SEVERITY",
    "DEFERRED_CODES",
    "DYNAMIC_SOURCE_KINDS",
    "IMPLEMENTED_CODES",
    "VALID_MODES",
    "ContextLintBlocked",
    "LintConfig",
    "LintFinding",
    "LintReport",
    "lint_context",
    "raise_if_blocked",
]

#: 诊断码 → 严重度（只登记首版实现的码）。
CODE_SEVERITY: dict[str, str] = {
    "CLC-002": "P1",
    "CLC-003": "P2",
    "CLC-005": "P1",
    "CLC-006": "P1",
    "CLC-008": "P1",
    "CLC-009": "P2",
    "CLC-010": "P1",
    "CLC-011": "P2",
    "CLC-013": "P2",
    "CLC-016": "P0",
}

#: 首版明确不实现的码（不得为了凑编号伪造检测）。
DEFERRED_CODES: frozenset[str] = frozenset(
    {"CLC-001", "CLC-004", "CLC-007", "CLC-012", "CLC-014", "CLC-015"}
)

IMPLEMENTED_CODES: frozenset[str] = frozenset(CODE_SEVERITY)

#: 运行模式；非法值由 :class:`LintConfig` 回落 ``shadow``。
VALID_MODES: tuple[str, ...] = ("off", "shadow", "warn", "block")

#: head 分区里不允许出现的动态来源（会打散 provider 前缀缓存）。
DYNAMIC_SOURCE_KINDS: frozenset[str] = frozenset({"memory", "task", "history", "tool"})

#: 只允许 P0/P1 参与阻断。
_BLOCKABLE_SEVERITIES = frozenset({"P0", "P1"})

#: finding 里字符串字段的最大长度（防止调用方误传长文本撑大事件）。
_MAX_TOKEN_CHARS = 64
_MAX_SECTION_IDS = 16

_SEVERITY_RANK = {"P0": 0, "P1": 1, "P2": 2}


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LintFinding:
    """单条诊断结果。

    只允许 ``code / severity / message / section_ids / details``；``message`` 是固定
    短描述，``details`` 只放计数/枚举/ID，**禁止**放入用户输入、工具结果、记忆正文、
    token 或密钥（04 §3.1）。
    """

    code: str
    severity: str
    message: str
    section_ids: tuple[str, ...]
    details: dict[str, int | str]


@dataclass(frozen=True)
class LintReport:
    """一次 lint 的完整结果。"""

    findings: tuple[LintFinding, ...]
    mode: str
    blocked: bool

    @property
    def codes(self) -> tuple[str, ...]:
        """命中的诊断码（按输出顺序，已去重）。"""
        return tuple(dict.fromkeys(finding.code for finding in self.findings))

    @property
    def warning_codes(self) -> tuple[str, ...]:
        """``warn`` 模式暴露给 manifest.warnings 的短码；其它模式为空。"""
        return self.codes if self.mode == "warn" else ()


class ContextLintBlocked(RuntimeError):
    """``block`` 模式下命中白名单 P0/P1 码时抛出；文案不含正文。"""

    def __init__(self, report: LintReport) -> None:
        self.report = report
        codes = ",".join(report.codes)
        super().__init__(f"上下文诊断拦截（{codes or 'no-code'}）")


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LintConfig:
    """Lint 配置（全部带安全默认；非法值回落默认，不抛异常）。"""

    mode: str = "shadow"
    block_codes: frozenset[str] = frozenset()
    warn_ratio: float = 0.60
    react_context_max_chars: int = 60_000
    tool_context_max_chars: int = 4_000
    memory_sync_stale_seconds: int = 600
    repeated_tool_call_threshold: int = 3
    debt_warn_consecutive_steps: int = 2

    @classmethod
    def from_settings(cls, settings: Any = None) -> "LintConfig":
        """从任意同名属性对象（``app.core.config.settings`` 或 fake）读取并钳制。"""

        def _get(name: str, default: Any) -> Any:
            if settings is None:
                return default
            return getattr(settings, name, default)

        mode = str(_get("context_lint_mode", "shadow") or "shadow").strip().lower()
        if mode not in VALID_MODES:
            mode = "shadow"

        raw_codes = _get("context_lint_block_codes", "")
        block_codes = _parse_codes(raw_codes)

        try:
            warn_ratio = float(_get("context_lint_warn_ratio", 0.60))
        except (TypeError, ValueError):
            warn_ratio = 0.60
        if not 0.0 <= warn_ratio <= 1.0:
            warn_ratio = 0.60

        def _int(name: str, default: int, minimum: int = 1) -> int:
            try:
                value = int(_get(name, default))
            except (TypeError, ValueError):
                return default
            return value if value >= minimum else default

        return cls(
            mode=mode,
            block_codes=block_codes,
            warn_ratio=warn_ratio,
            react_context_max_chars=_int("react_context_max_chars", 60_000),
            tool_context_max_chars=_int("tool_context_max_chars", 4_000),
            memory_sync_stale_seconds=_int("context_lint_memory_sync_stale_seconds", 600),
            repeated_tool_call_threshold=_int(
                "context_lint_repeated_tool_call_threshold", 3, minimum=2
            ),
            debt_warn_consecutive_steps=_int(
                "context_lint_debt_warn_consecutive_steps", 2, minimum=2
            ),
        )


def _parse_codes(raw: Any) -> frozenset[str]:
    """解析 block 码配置：支持逗号分隔字符串或字符串序列；只保留已实现码。"""
    if raw is None:
        return frozenset()
    if isinstance(raw, str):
        parts = raw.replace(";", ",").split(",")
    elif isinstance(raw, (list, tuple, set, frozenset)):
        parts = [str(item) for item in raw]
    else:
        return frozenset()
    codes = {part.strip().upper() for part in parts if part and part.strip()}
    return frozenset(code for code in codes if code in CODE_SEVERITY)


# ---------------------------------------------------------------------------
# Duck typing 工具（不读取 content 字段）
# ---------------------------------------------------------------------------


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        if isinstance(value, bool):
            return int(value)
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if isinstance(value, bool):
            return float(value)
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return False


def _iter_objects(value: Any) -> tuple[Any, ...]:
    """把 list/tuple/单个 Mapping 归一成对象元组；其它类型忽略。"""
    if value is None:
        return ()
    if isinstance(value, Mapping):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(item for item in value if item is not None)
    return ()


def _token(value: Any, limit: int = _MAX_TOKEN_CHARS) -> str:
    """短字符串：去换行、截断；只用于 ID/枚举，绝不接收正文。"""
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def _clean_details(details: Mapping[str, Any]) -> dict[str, int | str]:
    clean: dict[str, int | str] = {}
    for key, value in details.items():
        name = _token(key)
        if isinstance(value, bool):
            clean[name] = int(value)
        elif isinstance(value, int):
            clean[name] = max(value, 0)
        else:
            clean[name] = _token(value)
    return clean


def _finding(
    code: str,
    message: str,
    *,
    section_ids: Iterable[Any] = (),
    details: Mapping[str, Any] | None = None,
) -> LintFinding:
    ids: list[str] = []
    for value in section_ids:
        token = _token(value)
        if token and token not in ids:
            ids.append(token)
        if len(ids) >= _MAX_SECTION_IDS:
            break
    return LintFinding(
        code=code,
        severity=CODE_SEVERITY[code],
        message=_token(message, limit=160),
        section_ids=tuple(ids),
        details=_clean_details(details or {}),
    )


# ---------------------------------------------------------------------------
# 各诊断码
# ---------------------------------------------------------------------------


def _lint_clc_002(
    debt: Any, debt_history: Sequence[Any], config: LintConfig
) -> list[LintFinding]:
    ratio = config.warn_ratio
    consecutive = max(0, _as_int(_get(debt, "consecutive_over_ratio", 0)))
    samples = [_as_float(value, default=-1.0) for value in debt_history]
    trailing = 0
    for sample in reversed(samples):
        if sample >= ratio:
            trailing += 1
        else:
            break
    consecutive = max(consecutive, trailing)
    if consecutive < config.debt_warn_consecutive_steps:
        return []
    return [
        _finding(
            "CLC-002",
            "上下文负债连续高于告警阈值，检查是否需要补账提示（不自动注入）",
            section_ids=("context.debt",),
            details={"consecutive_steps": consecutive, "warn_ratio": f"{ratio:.2f}"},
        )
    ]


def _lint_clc_003(memory_sync: Any, config: LintConfig) -> list[LintFinding]:
    pending = max(0, _as_int(_get(memory_sync, "pending", 0)))
    inflight = max(0, _as_int(_get(memory_sync, "inflight", 0)))
    dead = max(0, _as_int(_get(memory_sync, "dead", 0)))
    oldest_age = max(0, _as_int(_get(memory_sync, "oldest_pending_age_seconds", 0)))
    stale = (pending + inflight) > 0 and oldest_age > config.memory_sync_stale_seconds
    if dead <= 0 and not stale:
        return []
    return [
        _finding(
            "CLC-003",
            "记忆向量同步存在积压或死信，检查 worker/Chroma（读时安全仍由 resolver 保证）",
            section_ids=("memory.vector_sync",),
            details={
                "pending": pending,
                "inflight": inflight,
                "dead": dead,
                "oldest_pending_age_seconds": oldest_age,
            },
        )
    ]


def _included_sections(manifest: Any) -> tuple[Any, ...]:
    sections: list[Any] = []
    for section in _iter_objects(_get(manifest, "sections", ())):
        if _as_bool(_get(section, "included", True)):
            sections.append(section)
    return tuple(sections)


def _budget_handled(manifest: Any) -> bool:
    """是否已有滑出/压缩动作（避免把「已处理」误报成「未处理」）。"""
    for section in _iter_objects(_get(manifest, "omitted", ())):
        reason = str(_get(section, "omission_reason", "") or "").strip().lower()
        if reason.startswith("evict") or reason.startswith("compress"):
            return True
    for flag in ("evicted", "compressed", "compacted", "budget_handled"):
        if _as_bool(_get(manifest, flag, False)):
            return True
    for warning in _iter_objects(_get(manifest, "warnings", ())):
        text = str(warning).strip().lower()
        if "context_evicted" in text or "context_compacted" in text:
            return True
    return False


def _manifest_total_chars(manifest: Any) -> int:
    raw = _get(manifest, "total_chars", None)
    if raw is not None:
        return max(0, _as_int(raw))
    return sum(max(0, _as_int(_get(section, "chars", 0))) for section in _included_sections(manifest))


def _lint_clc_005(manifest: Any, config: LintConfig) -> list[LintFinding]:
    if manifest is None:
        return []
    total = _manifest_total_chars(manifest)
    if total <= config.react_context_max_chars or _budget_handled(manifest):
        return []
    return [
        _finding(
            "CLC-005",
            "上下文总量超过 ReAct 预算且未触发滑出/压缩，检查预算守卫与旁路调用",
            section_ids=("prompt.total",),
            details={
                "total_chars": total,
                "max_chars": config.react_context_max_chars,
                "over_by": total - config.react_context_max_chars,
            },
        )
    ]


def _has_ledger_ref(section: Any) -> bool:
    if _as_bool(_get(section, "has_ledger_ref", False)):
        return True
    if _as_int(_get(section, "ledger_ref", 0)) > 0:
        return True
    source_ref = str(_get(section, "source_ref", "") or "")
    return "tool_result_events#" in source_ref


def _lint_clc_006(manifest: Any, config: LintConfig) -> list[LintFinding]:
    if manifest is None:
        return []
    offenders = [
        section
        for section in _included_sections(manifest)
        if str(_get(section, "source_kind", "") or "").strip().lower() == "tool"
        and _as_int(_get(section, "chars", 0)) > config.tool_context_max_chars
        and not _has_ledger_ref(section)
    ]
    if not offenders:
        return []
    section_ids = [_get(section, "section_id", "") for section in offenders]
    largest = max(_as_int(_get(section, "chars", 0)) for section in offenders)
    return [
        _finding(
            "CLC-006",
            "工具分区单条超限且没有账本坐标，折叠前必须入账，否则不可回溯",
            section_ids=section_ids,
            details={
                "count": len(offenders),
                "largest_chars": largest,
                "max_chars": config.tool_context_max_chars,
            },
        )
    ]


def _lint_clc_008(handoff: Any, is_resume: bool) -> list[LintFinding]:
    if not is_resume:
        return []
    missing = handoff is None or (isinstance(handoff, Mapping) and not handoff)
    if not missing:
        return []
    return [
        _finding(
            "CLC-008",
            "恢复任务缺少 latest handoff，读取失败时应标记而不是伪造",
            section_ids=("handoff.latest",),
            details={"reason": "handoff_missing"},
        )
    ]


def _lint_clc_009(manifest: Any) -> list[LintFinding]:
    offenders = [
        section
        for section in _included_sections(manifest)
        if str(_get(section, "position", "") or "").strip().lower() == "head"
        and str(_get(section, "source_kind", "") or "").strip().lower()
        in DYNAMIC_SOURCE_KINDS
    ]
    if not offenders:
        return []
    kinds = sorted(
        {
            str(_get(section, "source_kind", "") or "").strip().lower()
            for section in offenders
        }
    )
    return [
        _finding(
            "CLC-009",
            "head 分区包含动态来源，应移到 body/tail 以保护前缀缓存",
            section_ids=[_get(section, "section_id", "") for section in offenders],
            details={"count": len(offenders), "kinds": ",".join(kinds)},
        )
    ]


def _lint_clc_010(debt: Any) -> list[LintFinding]:
    offenders: list[Any] = []
    omitted_chars = 0
    for omission in _iter_objects(_get(debt, "open_omissions", ())):
        chars = max(0, _as_int(_get(omission, "omitted_chars", 0)))
        if chars <= 0:
            continue
        if _as_int(_get(omission, "ledger_ref", 0)) > 0:
            continue
        offenders.append(omission)
        omitted_chars += chars
    if not offenders:
        return []
    return [
        _finding(
            "CLC-010",
            "省略内容没有账本坐标，明确不可回溯，不得声称已入账",
            section_ids=("context.debt",),
            details={"count": len(offenders), "omitted_chars": omitted_chars},
        )
    ]


def _lint_clc_011(
    tool_calls: Sequence[Any], config: LintConfig
) -> list[LintFinding]:
    counts: dict[tuple[str, str], int] = {}
    for call in _iter_objects(tool_calls):
        tool = _token(_get(call, "tool", ""))
        args_hash = _token(_get(call, "args_hash", ""))
        if not tool:
            continue
        key = (tool, args_hash)
        counts[key] = counts.get(key, 0) + 1
    repeats = [count for count in counts.values() if count >= config.repeated_tool_call_threshold]
    if not repeats:
        return []
    return [
        _finding(
            "CLC-011",
            "同一 run 内相同工具调用重复，注入已尝试提示或返回缓存，不自动副作用重试",
            section_ids=("history.tool",),
            details={"max_repeats": max(repeats), "repeated_pairs": len(repeats)},
        )
    ]


def _lint_clc_013(compression: Any) -> list[LintFinding]:
    if compression is None:
        return []
    marker_present = _as_bool(
        _get(compression, "marker_present", _get(compression, "input_has_marker", False))
    )
    recompressed = _as_bool(
        _get(compression, "recompressed", _get(compression, "compressed_again", False))
    )
    if not (marker_present and recompressed):
        return []
    return [
        _finding(
            "CLC-013",
            "输入已含压缩标记仍被再次压缩，应改为从原文重新生成摘要",
            section_ids=("history.short_term",),
            details={"recompressed": 1},
        )
    ]


def _lint_clc_016(memory_sync: Any) -> list[LintFinding]:
    if memory_sync is None:
        return []
    dead_deletes = max(0, _as_int(_get(memory_sync, "dead_delete_count", 0)))
    if dead_deletes <= 0:
        for item in _iter_objects(_get(memory_sync, "items", ())):
            if (
                str(_get(item, "action", "") or "").strip().lower() == "delete"
                and str(_get(item, "status", "") or "").strip().lower() == "dead"
            ):
                dead_deletes += 1
    still_recalled = _as_bool(
        _get(
            memory_sync,
            "deleted_memory_visible",
            _get(memory_sync, "deleted_still_recalled", False),
        )
    )
    if dead_deletes <= 0 or not still_recalled:
        return []
    return [
        _finding(
            "CLC-016",
            "删除同步进入死信且原记忆仍可召回，应重放删除并阻断新增共享召回",
            section_ids=("memory.vector_sync",),
            details={"dead_deletes": dead_deletes},
        )
    ]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def lint_context(
    *,
    manifest: Any = None,
    debt: Any = None,
    debt_history: Sequence[Any] = (),
    handoff: Any = None,
    is_resume: bool = False,
    memory_sync: Any = None,
    tool_calls: Sequence[Any] = (),
    compression: Any = None,
    config: LintConfig | None = None,
) -> LintReport:
    """运行只读诊断，返回 :class:`LintReport`。

    入参全部是结构（Mapping 或同名属性对象），不读取任何 ``content`` 字段；
    缺省/畸形结构按「该码不触发」处理，不抛异常（Lint 是旁路，不得阻断主链路）。
    """
    cfg = config or LintConfig()
    if cfg.mode == "off":
        return LintReport(findings=(), mode="off", blocked=False)

    findings: list[LintFinding] = []
    findings.extend(_lint_clc_002(debt, debt_history, cfg))
    findings.extend(_lint_clc_003(memory_sync, cfg))
    findings.extend(_lint_clc_005(manifest, cfg))
    findings.extend(_lint_clc_006(manifest, cfg))
    findings.extend(_lint_clc_008(handoff, is_resume))
    findings.extend(_lint_clc_009(manifest))
    findings.extend(_lint_clc_010(debt))
    findings.extend(_lint_clc_011(tool_calls, cfg))
    findings.extend(_lint_clc_013(compression))
    findings.extend(_lint_clc_016(memory_sync))

    # 稳定顺序：先严重度（P0→P2），再码值；保证同一输入重复运行结果一致。
    findings.sort(key=lambda finding: (_SEVERITY_RANK.get(finding.severity, 9), finding.code))

    blocked = False
    if cfg.mode == "block" and cfg.block_codes:
        blocked = any(
            finding.code in cfg.block_codes
            and finding.severity in _BLOCKABLE_SEVERITIES
            for finding in findings
        )
    return LintReport(findings=tuple(findings), mode=cfg.mode, blocked=blocked)


def raise_if_blocked(report: LintReport) -> None:
    """``block`` 模式命中白名单 P0/P1 时抛出；W1 在 LLM 调用前调用。"""
    if report.blocked:
        raise ContextLintBlocked(report)
