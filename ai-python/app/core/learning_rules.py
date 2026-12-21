"""学习与适应（LA-1）确定性规则纯函数模块。

设计约束（docs/06-learning-adaptation-design.md §3 D-LA-02 / §5.1 / §6.1 / §6.2）：
- 零 IO、零 LLM、零随机；同一输入必须得到同一输出，可单测、可回放；
- 确定性规则负责效用更新（带权加减 + 夹紧 + 90 天半衰期 + 验证/置信度判定）；
- 权重表集中在 :data:`SIGNAL_DELTA`，初始值照设计默认；运行时可用配置覆盖（不改代码）。

本模块是 Python / Java 共用公式的 Python 单一实现来源：Java 只应用 Python 传来的
delta 并做范围校验，不重算权重表（§6.1 公式单一实现）。
"""

from __future__ import annotations

import hashlib
import math
from typing import Any, Callable, Mapping, Optional, Sequence

__all__ = [
    "DEFAULT_LAMBDA_UTIL",
    "DEFAULT_UTILITY",
    "HARD_EXCLUDE_SIGNALS",
    "MAX_DELTA",
    "MIN_UTILITY",
    "MAX_UTILITY",
    "NEGATIVE_SIGNALS",
    "POSITIVE_SIGNALS",
    "SIGNAL_DELTA",
    "SIGNAL_NAMES",
    "apply_decay",
    "apply_feedback",
    "clamp_utility",
    "decide_terminal_signal",
    "downshift_confidence",
    "effective_signal_delta",
    "normalize_confidence",
    "rank_candidates",
    "rrf_fuse",
    "signal_dedupe_key",
    "utility_factor",
]

#: 中性效用分（冷启动默认值；系数 1.0，新记忆不吃亏）
DEFAULT_UTILITY: float = 0.5

#: 效用夹紧范围（§6.1）
MIN_UTILITY: float = 0.05
MAX_UTILITY: float = 0.95

#: 单次 delta 绝对值上限（Java 校验口径）
MAX_DELTA: float = 0.3

#: 效用重排默认强度（§6.2）
DEFAULT_LAMBDA_UTIL: float = 0.25

#: 半衰期（天）：相对中性值 0.5 衰减（§6.1）
UTILITY_HALF_LIFE_DAYS: float = 90.0

#: 信号权重表（§5.1 初始值；单一常量表，随影子期数据调参属配置变更）
SIGNAL_DELTA: dict[str, float] = {
    "explicit_positive": 0.12,
    "explicit_negative": -0.25,
    "task_verified_success": 0.05,
    "task_reused_success": 0.08,
    "task_failed": -0.03,
    "retry_after_failure": -0.06,
    "user_correction": -0.15,
    "user_stop": -0.05,
    "memory_edited": -0.20,
    # 硬排除：移出检索、不参与效用运算（apply_feedback 对 utility 保持不变）
    "memory_rejected": 0.0,
}

#: 全部信号名（冻结枚举，§5.1）
SIGNAL_NAMES: tuple[str, ...] = tuple(SIGNAL_DELTA.keys())

#: 正向信号（只有这两类/显式正向才算正反馈；沉默不是正反馈）
POSITIVE_SIGNALS: frozenset[str] = frozenset(
    {
        "explicit_positive",
        "task_verified_success",
        "task_reused_success",
    }
)

#: 硬排除信号：移出检索，不参与效用运算
HARD_EXCLUDE_SIGNALS: frozenset[str] = frozenset({"memory_rejected"})

#: 负向信号（除正向/硬排除外的全部信号）
NEGATIVE_SIGNALS: frozenset[str] = frozenset(
    name for name in SIGNAL_NAMES if name not in POSITIVE_SIGNALS and name not in HARD_EXCLUDE_SIGNALS
)

#: 置信度档位（由高到低）
_CONFIDENCE_ORDER: tuple[str, ...] = ("low", "medium", "high")


def normalize_confidence(value: Optional[str]) -> str:
    """规整置信度取值；缺失/非法按 ``medium``（中性默认）处理。"""
    text = str(value or "").strip().lower()
    return text if text in _CONFIDENCE_ORDER else "medium"


def downshift_confidence(value: Optional[str], steps: int = 1) -> str:
    """置信度降档（向 low 方向，封底 low）。"""
    current = normalize_confidence(value)
    index = max(0, _CONFIDENCE_ORDER.index(current) - max(0, int(steps)))
    return _CONFIDENCE_ORDER[index]


def clamp_utility(value: float) -> float:
    """把效用分夹紧到 ``[MIN_UTILITY, MAX_UTILITY]``（对非法值按中性值处理）。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = DEFAULT_UTILITY
    if math.isnan(number):
        number = DEFAULT_UTILITY
    if number < MIN_UTILITY:
        return MIN_UTILITY
    if number > MAX_UTILITY:
        return MAX_UTILITY
    return number


def apply_decay(utility: float, days: float) -> float:
    """相对中性值 0.5 的半衰期衰减：``0.5 + (u - 0.5) * 0.5 ** (days / 90)``。

    - ``days <= 0`` 或非法值 → 不衰减（原值夹紧后返回）；
    - 结果仍在夹紧范围内（0.5 是固定点；u 在 [0.05,0.95] 时衰减后不会越界）。
    """
    base = clamp_utility(utility)
    try:
        elapsed = float(days)
    except (TypeError, ValueError):
        elapsed = 0.0
    if math.isnan(elapsed) or elapsed <= 0:
        return base
    decayed = DEFAULT_UTILITY + (base - DEFAULT_UTILITY) * (0.5 ** (elapsed / UTILITY_HALF_LIFE_DAYS))
    return clamp_utility(decayed)


def utility_factor(utility: float, *, lambda_util: float = DEFAULT_LAMBDA_UTIL) -> float:
    """效用乘子：``1 + λ_util × (utility - 0.5) × 2``（冷启动 0.5 → 1.0）。"""
    try:
        lam = float(lambda_util)
    except (TypeError, ValueError):
        lam = DEFAULT_LAMBDA_UTIL
    return 1.0 + lam * (clamp_utility(utility) - DEFAULT_UTILITY) * 2.0


def effective_signal_delta(
    signal: str,
    overrides: Optional[Mapping[str, Any]] = None,
) -> float:
    """取信号权重：常量表为基线，可被配置覆盖（覆盖值必须落在 ``[-0.3, 0.3]``）。"""
    name = str(signal or "").strip()
    if name not in SIGNAL_DELTA:
        raise ValueError(f"未知学习信号：{signal!r}")
    delta = float(SIGNAL_DELTA[name])
    if isinstance(overrides, Mapping) and name in overrides:
        try:
            candidate = float(overrides[name])
        except (TypeError, ValueError):
            candidate = delta
        if not math.isnan(candidate) and abs(candidate) <= MAX_DELTA + 1e-9:
            delta = candidate
    return delta


def apply_feedback(
    utility: float,
    confirm: int,
    contradict: int,
    signal: str,
    *,
    days_since: float = 0.0,
    initial_confidence: Optional[str] = None,
    overrides: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """按确定性规则应用一次反馈，返回新的效用/计数/验证/置信度。

    - ``u' = clamp(u + δ, 0.05, 0.95)``（单次结算）；
    - ``u'' = 0.5 + (u' - 0.5) * 0.5 ** (days_since / 90)``（90 天半衰期）；
    - ``verified = confirm_count >= 2 and confirm_count > contradict_count``；
    - ``confidence``：从 ``initial_confidence``（缺省 medium）起步；
      ``contradict_count >= 1`` 降一档；``>= 2`` 直接 low；
    - ``memory_rejected`` 为硬排除信号：不参与运算，效用/计数保持原值。
    """
    name = str(signal or "").strip()
    if name not in SIGNAL_DELTA:
        raise ValueError(f"未知学习信号：{signal!r}")

    current_utility = clamp_utility(utility)
    try:
        confirms = max(0, int(confirm))
    except (TypeError, ValueError):
        confirms = 0
    try:
        contradicts = max(0, int(contradict))
    except (TypeError, ValueError):
        contradicts = 0
    base_confidence = normalize_confidence(initial_confidence)

    if name in HARD_EXCLUDE_SIGNALS:
        return {
            "utility": round(current_utility, 3),
            "confirm_count": confirms,
            "contradict_count": contradicts,
            "verified": bool(confirms >= 2 and confirms > contradicts),
            "confidence": _confidence_after(contradicts, base_confidence),
        }

    delta = effective_signal_delta(name, overrides)
    updated = clamp_utility(current_utility + delta)
    updated = apply_decay(updated, days_since)
    if name in POSITIVE_SIGNALS:
        confirms += 1
    else:
        contradicts += 1

    return {
        "utility": round(clamp_utility(updated), 3),
        "confirm_count": confirms,
        "contradict_count": contradicts,
        "verified": bool(confirms >= 2 and confirms > contradicts),
        "confidence": _confidence_after(contradicts, base_confidence),
    }


def _confidence_after(contradict_count: int, base_confidence: str) -> str:
    if contradict_count >= 2:
        return "low"
    if contradict_count >= 1:
        return downshift_confidence(base_confidence, 1)
    return normalize_confidence(base_confidence)


def decide_terminal_signal(
    *,
    task_status: str,
    budget_exceeded: bool,
    verify_passed: Optional[bool],
    retried: bool,
    user_corrected: bool,
    user_stopped: bool,
    verify_missing: bool,
) -> Optional[str]:
    """终态信号判定（§5.1 / D2）。

    返回单个信号名或 ``None``（不结算任何效用）：
    - 非终态 / ``waiting_input`` → ``None``；
    - 用户纠正 → ``user_correction``（强负向）；
    - 用户停止或 ``cancelled`` → ``user_stop``；
    - 预算超限或 ``error`` → ``task_failed``（弱负向，不写正反馈）；
    - ``done``：仅当 verify 通过且 **verify 未缺失** 才结算正向；
      verify 缺失（``verify_missing=True``）或 ``verify_passed`` 非 True → ``None``（D2）；
      重试后再成功 → ``retry_after_failure``；否则 → ``task_verified_success``
      （若本次召回并使用了记忆，由调用方升级为 ``task_reused_success``）。
    """
    status = str(task_status or "").strip().lower()
    if status in ("waiting_input", "planning", "executing", "paused", "retrying", "created"):
        return None
    if user_corrected:
        return "user_correction"
    if user_stopped or status == "cancelled":
        return "user_stop"
    if budget_exceeded:
        return "task_failed"
    if status == "error":
        return "task_failed"
    if status != "done":
        return None
    if verify_missing or verify_passed is not True:
        return None
    if retried:
        return "retry_after_failure"
    return "task_verified_success"


def signal_dedupe_key(
    task_id: int,
    run_id: str,
    signal: str,
    attempt_no: int = 0,
) -> str:
    """信号幂等键：``sha256(task_id|run_id|signal|attempt_no)``（§5.2）。"""
    raw = f"{int(task_id)}|{str(run_id or '')}|{str(signal or '').strip()}|{int(attempt_no or 0)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _candidate_relevance(candidate: Mapping[str, Any]) -> float:
    """相关性：优先显式 ``relevance``，否则由 ``1 - distance`` 归一化到 [0,1]。"""
    if candidate.get("relevance") is not None:
        try:
            value = float(candidate["relevance"])
        except (TypeError, ValueError):
            return 0.0
        if math.isnan(value):
            return 0.0
        return max(0.0, min(1.0, value))
    distance = candidate.get("distance")
    if distance is None:
        return 0.0
    try:
        value = float(distance)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(value):
        return 0.0
    return max(0.0, min(1.0, 1.0 - value))


def rank_candidates(
    candidates: Sequence[Mapping[str, Any]],
    *,
    lambda_util: float = DEFAULT_LAMBDA_UTIL,
) -> list[dict[str, Any]]:
    """效用重排纯函数（§6.2）。

    ``final = relevance × (1 + λ_util × (utility - 0.5) × 2)``；
    按 final 降序返回，同分保持输入顺序（稳定排序）。
    - 冷启动 ``utility=0.5`` → 乘子 1.0，不改变相对顺序；
    - 不修改入参（返回浅拷贝并附加 ``relevance`` / ``utility`` / ``utility_factor`` / ``final``）。
    """
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for index, raw in enumerate(candidates or ()):
        if not isinstance(raw, Mapping):
            continue
        item = dict(raw)
        relevance = _candidate_relevance(raw)
        utility_raw = raw.get("utility_score", raw.get("utility", DEFAULT_UTILITY))
        try:
            utility_value = float(utility_raw)
        except (TypeError, ValueError):
            utility_value = DEFAULT_UTILITY
        if math.isnan(utility_value):
            utility_value = DEFAULT_UTILITY
        utility_value = max(0.0, min(1.0, utility_value))
        factor = utility_factor(utility_value, lambda_util=lambda_util)
        final = relevance * factor
        item["relevance"] = round(relevance, 6)
        item["utility"] = round(utility_value, 6)
        item["utility_factor"] = round(factor, 6)
        item["final"] = round(final, 6)
        item["final_score"] = round(final, 6)
        scored.append((final, index, item))
    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return [entry[2] for entry in scored]


def _default_rrf_key(item: Any) -> str:
    if isinstance(item, Mapping):
        memory_type = str(item.get("memory_type") or "memory")
        for field in ("source_id", "memory_id", "id"):
            value = item.get(field)
            if value is not None and not isinstance(value, bool):
                return f"{memory_type}:{value}"
    return str(item)


def rrf_fuse(
    rankings: Mapping[str, Sequence[Any]],
    *,
    k: int = 60,
    weights: Optional[Mapping[str, float]] = None,
    key_fn: Optional[Callable[[Any], str]] = None,
) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion（§6.4）：``rrf(d) = Σ_r w_r / (k + rank_r(d))``。

    - ``rankings``：``{路径名: 已排序候选列表}``（rank 从 1 开始）；
    - ``weights``：缺省权重 1.0（调用方传 ``{"vector": 1.0, "fts": 0.8}``）；
    - 纯函数、确定性：同分按首次出现顺序稳定排序；不修改入参；
    - 返回 ``[{key, rrf_score, ranks, sources, item}]``。
    """
    try:
        kk = float(k)
    except (TypeError, ValueError):
        kk = 60.0
    if kk <= 0:
        kk = 60.0
    weights_map: Mapping[str, float] = weights if isinstance(weights, Mapping) else {}
    key_resolver = key_fn or _default_rrf_key

    fused: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for path, items in (rankings or {}).items():
        try:
            weight = float(weights_map.get(path, 1.0))
        except (TypeError, ValueError):
            weight = 1.0
        for index, item in enumerate(items or ()):
            key = key_resolver(item)
            rank = index + 1
            entry = fused.get(key)
            if entry is None:
                entry = {
                    "key": key,
                    "rrf_score": 0.0,
                    "ranks": {},
                    "sources": [],
                    "item": dict(item) if isinstance(item, Mapping) else item,
                }
                fused[key] = entry
                order.append(key)
            entry["rrf_score"] += weight / (kk + rank)
            entry["ranks"][path] = rank
            if path not in entry["sources"]:
                entry["sources"].append(path)

    result: list[dict[str, Any]] = []
    for position, key in enumerate(order):
        entry = fused[key]
        item = entry["item"]
        enriched = {
            **entry,
            "rrf_score": round(float(entry["rrf_score"]), 8),
        }
        if isinstance(item, Mapping):
            enriched["item"] = {**item, "rrf_score": enriched["rrf_score"]}
        result.append((position, enriched))
    result.sort(key=lambda pair: (-pair[1]["rrf_score"], pair[0]))
    return [entry for _, entry in result]
