"""本文件用途：写后校验（post-write verification）纯核心。

为什么需要
----------
Agent 工具自报 ``success`` 不等于副作用真的发生（典型：消息发送接口超时但调用方拿到
一个宽松的成功响应、写库事务回滚、外部动作被对方拒收）。本项目此前的工具结果只进
step/output_result 与对话，没有“写后复核”这一层，存在“假完成”风险。

本模块只做**纯决策**：调用方把工具结果（ToolOutcome）与一个只读探针（probe）注入，
函数返回 verified / failed / unverified / skipped。探针的真实 IO（查发送记录、回查数据库、
读回文件）由接线层提供，本模块零 IO、零 LLM、零第三方依赖。

边界
----
- 只读工具（检索/读取）默认 ``skipped``，不做无意义的复核；
- 写/外部动作必须提供探针；**没有探针 = unverified，不允许计入完成**（防假完成的第一原则）；
- 探针异常时保守判 unverified（不把“无法确认”当成“成功”）；
- 探针约定为**只读**，不得再次产生副作用；本模块不做第二次写操作。
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal, Mapping, Sequence

VerificationMode = Literal["read_only", "write", "external"]
#: 2026-12-16（P1-4）：新增 ``blocked`` —— 写/外部工具因用户拒绝、审批超时、
#: 策略 deny 而「确定未执行」。它不是失败：不阻断任务完成，只作为审计事实展示。
VerificationStatus = Literal["verified", "failed", "unverified", "blocked", "skipped"]

# ---------------------------------------------------------------------------
# 证据脱敏（R-11）：只保留短字段，密钥/正文类键一律丢弃
# ---------------------------------------------------------------------------

#: 证据字段数上限（防探针误把整份数据塞进来）
MAX_EVIDENCE_FIELDS = 24
#: 单个证据字符串上限（路径通常 <300；正文/密钥键已被拒绝，这里再兜底截断）
MAX_EVIDENCE_STRING = 300
#: 列表型证据（如 sheets/ids）保留的元素上限
MAX_EVIDENCE_ITEMS = 24

_SENSITIVE_EVIDENCE_SEGMENTS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "token",
        "apikey",
        "accesskey",
        "privatekey",
        "credential",
        "credentials",
        "authorization",
        "cookie",
        "session",
        "content",
        "body",
        "text",
        "stdout",
        "stderr",
        "source",
        "prompt",
        "script",
        "command",
        "private",
    }
)
_SENSITIVE_EVIDENCE_COMPACT = (
    "password",
    "secret",
    "token",
    "apikey",
    "accesskey",
    "privatekey",
    "credential",
)


def _is_sensitive_evidence_key(key: str) -> bool:
    """按键名分词判断是否敏感（``exit_code`` 不因含 code 被误伤）。"""
    normalized = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).lower()
    segments = [part for part in re.split(r"[^a-z0-9]+", normalized) if part]
    if any(part in _SENSITIVE_EVIDENCE_SEGMENTS for part in segments):
        return True
    compact = "".join(segments)
    return any(word in compact for word in _SENSITIVE_EVIDENCE_COMPACT)


def _short_scalar(value: Any) -> Any:
    """把证据值收敛为 JSON 可序列化的短标量；其余类型返回 ``None``（由调用方丢弃）。"""
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        if len(value) <= MAX_EVIDENCE_STRING:
            return value
        return value[: MAX_EVIDENCE_STRING - 1] + "…"
    if value is None:
        return None
    return None


def sanitize_evidence(evidence: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """证据脱敏：丢弃密钥/正文键、嵌套对象与非短标量，截断长字符串。

    R-11 验收口径：``evidence`` 只放 path/size/hash/probe_at/exit_code/format/sheets
    这类短字段，**不得**放文件正文、密钥、凭据或命令输出。键名命中敏感词（token/
    password/secret/content/stdout/...）时整项丢弃，而不是改写后保留。
    """
    if not isinstance(evidence, Mapping):
        return None
    cleaned: dict[str, Any] = {}
    for raw_key, value in evidence.items():
        if len(cleaned) >= MAX_EVIDENCE_FIELDS:
            break
        key = str(raw_key).strip()
        if not key or len(key) > 64 or _is_sensitive_evidence_key(key):
            continue
        if isinstance(value, (str, bool, int, float)) or value is None:
            cleaned[key] = _short_scalar(value)
        elif isinstance(value, (list, tuple)):
            items = [
                _short_scalar(item)
                for item in list(value)[:MAX_EVIDENCE_ITEMS]
                if isinstance(item, (str, bool, int, float)) or item is None
            ]
            cleaned[key] = items
        # 嵌套 Mapping / 其他对象直接丢弃（可能夹带正文）
    return cleaned or None


@dataclass(frozen=True)
class ToolOutcome:
    """工具执行结果的最小归一化形态（接线层负责从各工具原始返回映射）。"""

    ok: bool
    error: str | None = None
    data: Any = None


def outcome_from_mapping(raw: Mapping[str, Any]) -> ToolOutcome:
    """从常见返回结构抽取 ``ok`` / ``error``。

    支持 ``ok`` 或 ``success`` 布尔字段；错误描述依次取 ``error`` / ``error_msg`` /
    ``message``。缺失 ``ok`` 且没有 ``success`` 时**按失败处理**（不默认成功）。
    """
    if "ok" in raw:
        ok_value = raw.get("ok")
    elif "success" in raw:
        ok_value = raw.get("success")
    else:
        ok_value = False
    ok = ok_value if isinstance(ok_value, bool) else False
    error_value = raw.get("error") or raw.get("error_msg") or raw.get("message")
    error = str(error_value) if error_value not in (None, "") else None
    return ToolOutcome(ok=ok, error=error, data=raw.get("data"))


@dataclass(frozen=True)
class VerificationSpec:
    """一个工具侧效应应如何复核。

    ``mode=read_only`` → 跳过；``write`` / ``external`` → 必须有 probe。
    """

    tool: str
    mode: VerificationMode
    probe_label: str = "read_back"
    note: str = ""


@dataclass(frozen=True)
class ProbeResult:
    """只读探针的结果。``evidence`` 只放可审计的短字段（不要塞密钥/完整凭据）。"""

    ok: bool
    evidence: Mapping[str, Any] | None = None
    reason: str = ""


@dataclass(frozen=True)
class VerificationResult:
    """写后校验结论 + 可审计的短证据（R-11）。

    ``evidence`` 的统一形态是 ``dict[str, Any] | None``，只含短字段；构造时经
    ``sanitize_evidence`` 脱敏，旧的四参构造（tool/status/reason/evidence）保持兼容。
    """

    tool: str
    status: VerificationStatus
    reason: str = ""
    evidence: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        # frozen dataclass：用 object.__setattr__ 归一化证据（映射 → 脱敏后的普通 dict）
        object.__setattr__(self, "evidence", sanitize_evidence(self.evidence))

    @property
    def blocks_completion(self) -> bool:
        """failed / unverified 都不允许把任务记为完成。"""
        return self.status in ("failed", "unverified")

    @property
    def verified(self) -> bool:
        return self.status == "verified"

    def to_dict(self) -> dict[str, Any]:
        """拍平成事件/阻塞项可用的短负载（不含正文/密钥，由构造期脱敏保证）。"""
        return {
            "tool": self.tool,
            "status": self.status,
            "reason": self.reason,
            "evidence": dict(self.evidence) if self.evidence else None,
        }


ProbeOutput = ProbeResult | Mapping[str, Any] | bool
Probe = Callable[[], ProbeOutput]
AsyncProbe = Callable[[], Awaitable[ProbeOutput]]

#: 探针超时上限（设计 §3.2：≤2s；超时保守 unverified）
PROBE_TIMEOUT_SECONDS = 2.0


def _normalize_probe(raw: ProbeOutput) -> ProbeResult:
    if isinstance(raw, ProbeResult):
        return raw
    if isinstance(raw, bool):
        return ProbeResult(ok=raw)
    if isinstance(raw, Mapping):
        ok_value = raw.get("ok", raw.get("verified", False))
        ok = ok_value if isinstance(ok_value, bool) else False
        evidence = raw.get("evidence")
        reason = raw.get("reason") or ""
        return ProbeResult(
            ok=ok,
            evidence=evidence if isinstance(evidence, Mapping) else None,
            reason=str(reason),
        )
    return ProbeResult(ok=False, reason="探针返回值无法识别")


def verify_side_effect(
    spec: VerificationSpec,
    outcome: ToolOutcome,
    probe: Probe | None = None,
) -> VerificationResult:
    """对一个工具调用做写后校验（同步探针；异步探针请用 ``verify_side_effect_async``）。

    顺序：只读跳过 → 工具自报失败即 failed（不调探针）→ 写/外部缺探针 unverified →
    探针通过 verified，否则 failed；探针异常保守 unverified。
    """
    if spec.mode == "read_only":
        return VerificationResult(spec.tool, "skipped", "只读工具无需写后校验")

    if not outcome.ok:
        detail = f"：{outcome.error}" if outcome.error else ""
        return VerificationResult(spec.tool, "failed", f"工具自报失败{detail}")

    if probe is None:
        return VerificationResult(
            spec.tool,
            "unverified",
            f"缺少 {spec.probe_label} 探针：工具自报成功不等于副作用已发生",
        )

    try:
        raw = probe()
        if inspect.isawaitable(raw):
            return VerificationResult(
                spec.tool,
                "unverified",
                f"{spec.probe_label} 为异步探针，请使用 verify_side_effect_async",
            )
        probe_result = _normalize_probe(raw)
    except Exception as exc:  # noqa: BLE001 - 探针失败必须保守处理
        return VerificationResult(
            spec.tool,
            "unverified",
            f"{spec.probe_label} 探针异常（{type(exc).__name__}），无法确认副作用",
        )

    return _from_probe(spec, probe_result)


async def verify_side_effect_async(
    spec: VerificationSpec,
    outcome: ToolOutcome,
    probe: Callable[[], Any] | None = None,
    *,
    timeout_seconds: float = PROBE_TIMEOUT_SECONDS,
) -> VerificationResult:
    """同 ``verify_side_effect``，但支持 async 探针并施加超时（超时 → unverified）。"""
    if spec.mode == "read_only":
        return VerificationResult(spec.tool, "skipped", "只读工具无需写后校验")

    if not outcome.ok:
        detail = f"：{outcome.error}" if outcome.error else ""
        return VerificationResult(spec.tool, "failed", f"工具自报失败{detail}")

    if probe is None:
        return VerificationResult(
            spec.tool,
            "unverified",
            f"缺少 {spec.probe_label} 探针：工具自报成功不等于副作用已发生",
        )

    try:
        raw = probe()
        if inspect.isawaitable(raw):
            raw = await asyncio.wait_for(raw, timeout=max(0.1, float(timeout_seconds)))
        probe_result = _normalize_probe(raw)
    except asyncio.TimeoutError:
        return VerificationResult(
            spec.tool,
            "unverified",
            f"{spec.probe_label} 探针超时（>{timeout_seconds:.1f}s），无法确认副作用",
        )
    except Exception as exc:  # noqa: BLE001 - 探针失败必须保守处理
        return VerificationResult(
            spec.tool,
            "unverified",
            f"{spec.probe_label} 探针异常（{type(exc).__name__}），无法确认副作用",
        )

    return _from_probe(spec, probe_result)


def _from_probe(spec: VerificationSpec, probe_result: ProbeResult) -> VerificationResult:
    if probe_result.ok:
        return VerificationResult(
            spec.tool,
            "verified",
            probe_result.reason or f"{spec.probe_label} 复核通过",
            probe_result.evidence,
        )
    return VerificationResult(
        spec.tool,
        "failed",
        probe_result.reason or f"{spec.probe_label} 复核未通过",
        probe_result.evidence,
    )


@dataclass(frozen=True)
class CompletionDecision:
    completed: bool
    blockers: tuple[VerificationResult, ...]
    summary: str


def decide_completion(results: Sequence[VerificationResult]) -> CompletionDecision:
    """一次任务/一轮执行的完成判定：任一 failed/unverified 即不得宣称完成。

    2026-12-16（P1-4）：``blocked``（用户拒绝/超时/策略拒绝导致的「确定未执行」）
    不计入 blockers——用户说「不」不等于任务失败；它只进入摘要，供前端/工作简报展示。
    """
    blockers = tuple(r for r in results if r.blocks_completion)
    blocked = tuple(r for r in results if r.status == "blocked")
    if not blockers:
        suffix = (
            f"（另有 {len(blocked)} 个写/外部操作被拒绝或超时未执行）" if blocked else ""
        )
        return CompletionDecision(True, (), "全部写后校验通过（或无需校验）" + suffix)
    parts = [f"{r.tool}:{r.status}" for r in blockers]
    return CompletionDecision(
        False,
        blockers,
        "存在未闭环的写后校验：" + "、".join(parts),
    )


def resolve_completion_gate(
    results: Sequence[VerificationResult],
) -> tuple[CompletionDecision, list[dict[str, object]]]:
    """完成闸统一口径：先按重试/同路径修复覆盖旧失败，再给出决策与**未闭环**阻断项。

    返回的 blocker 列表**不含**已被后续成功写入覆盖的失败记录（审计事件仍保留原始失败）。
    任务终态状态与执行闸必须共用本函数，避免出现「闸通过但 persist 拿原始失败记录判 error」
    的口径分裂（2026-12-22 P1-C 验收任务 16）。
    """
    resolved = supersede_retried_failures(results)
    decision = decide_completion(resolved)
    blockers = [
        item.to_dict()
        for item in resolved
        if item.status in ("failed", "unverified", "blocked")
    ]
    return decision, blockers


def _verification_path(item: VerificationResult) -> str | None:
    """取写后校验证据里的目标路径（规范化比较键）；缺失返回 None。"""
    evidence = item.evidence if isinstance(item.evidence, Mapping) else None
    raw = evidence.get("path") if evidence else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    return os.path.normcase(raw.strip())


def supersede_retried_failures(
    results: Sequence[VerificationResult],
) -> tuple[VerificationResult, ...]:
    """同一工具的「下一次执行」成功时，覆盖此前工具自报失败的阻断记录。

    口径（2026-12-13，用户确认「允许重试覆盖」；2026-12-16 扩展同路径修复）：

    1. 只覆盖 ``failed`` 且原因以「工具自报失败」开头的记录；
       ``unverified`` / 探针 failed 说明副作用仍未确认，保持阻断。
    2. 该工具后续任一次校验为 verified/skipped 即视为重试成功（连续多次失败后
       最终成功同样覆盖）；若之后没有成功记录则保留原阻断，避免把失败吞掉。
    3. 同一路径被**后续其他写工具**验证成功（如 apply_patch 失败后改用 file_edit
       修复同一文件）同样视为已修复；没有路径证据或路径不同则不覆盖。
    4. ``task_events`` 里的失败审计记录不删除；本函数只影响任务完成判定。
    """
    ordered = list(results)
    kept: list[VerificationResult] = []
    for index, item in enumerate(ordered):
        if item.status == "failed" and item.reason.startswith("工具自报失败"):
            later = ordered[index + 1 :]
            if any(
                row.tool == item.tool and row.status in ("verified", "skipped")
                for row in later
            ):
                continue
            failed_path = _verification_path(item)
            if failed_path and any(
                row.tool != item.tool
                and row.status == "verified"
                and _verification_path(row) == failed_path
                for row in later
            ):
                continue
        kept.append(item)
    return tuple(kept)


def register_policy(
    registry: dict[str, VerificationSpec],
    spec: VerificationSpec,
    *,
    replace: bool = False,
) -> None:
    """注册工具校验规格。重复注册默认报错，避免接线时静默覆盖安全策略。"""
    if not spec.tool:
        raise ValueError("VerificationSpec.tool 不能为空")
    if spec.tool in registry and not replace:
        raise ValueError(f"工具 {spec.tool} 已注册校验策略；如确需覆盖请显式 replace=True")
    registry[spec.tool] = spec


def get_policy(
    registry: Mapping[str, VerificationSpec], tool: str
) -> VerificationSpec | None:
    """查策略；None 表示接线层尚未为这个工具定义复核方式（不得默认成功）。"""
    return registry.get(tool)