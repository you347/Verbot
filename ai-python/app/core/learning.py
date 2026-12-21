"""学习与适应（LA-1）运行时接线：终态信号采集、私有效用落库、共享回调、影子诊断。

依据 docs/06-learning-adaptation-design.md：
- §5.1 反馈信号模型；§5.2 归一化与落账；§6.1 记忆效用与校准；
- §19.5 LA-04 终态信号采集与私有效用回写 / LA-06 召回排序接入（shadow 默认）。

边界（硬约束）：
- 私有记忆 ``agent_memories`` 由 Python 直写（仅效用列，不改正文）；
- 共享记忆 ``global_memories``、``memory_feedback`` 只经 Java 回调落地，Python 不直连；
- 开关 ``learning_feedback_enabled=false`` 时零调用、零事件；
- 任何失败 fail-soft（只记结构化日志，不含记忆正文），下一任务不受影响；
- 事件 payload 只含枚举/计数，禁止记忆正文与 ID 列表。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from app.core import learning_rules
from app.core.config import settings

logger = logging.getLogger(__name__)

__all__ = [
    "MAX_FEEDBACK_MEMORIES",
    "RECALL_MAPPING_KEY",
    "EXPLICIT_FEEDBACK_KEY",
    "RUNTIME_OVERRIDE_KEY",
    "apply_explicit_feedback",
    "apply_private_feedback",
    "clear_recall",
    "collect_terminal_signal",
    "decay_private_utilities",
    "get_recall",
    "get_runtime_override",
    "refresh_runtime_override",
    "remember_recall",
    "remember_recall_redis",
    "read_task_recall",
    "reset_for_tests",
    "resolve_recall_ranking",
    "settle_terminal_feedback",
    "task_ranking_bucket",
    "apply_targeted_feedback",
]

#: 单任务最多结算 K=5 条被召回记忆（§5.2）
MAX_FEEDBACK_MEMORIES = 5

#: 显式评价（LA-11 / D1）：任务→召回记忆 Redis 映射键与 TTL（7 天）
RECALL_MAPPING_KEY = "task:recall:{task_id}"
EXPLICIT_FEEDBACK_KEY = "task:feedback:{task_id}"
TASK_MEMORY_REDIS_TTL_SECONDS = 7 * 24 * 3600

#: 自动降级运行时覆盖（LA-15）：Java 作业写入，Python 召回读取并服从（切回 shadow）
RUNTIME_OVERRIDE_KEY = "learning:runtime:override"
_RUNTIME_OVERRIDE: dict[str, Any] = {}

#: 进程内已结算信号幂等缓存（避免同一进程重复回调/重复更新；跨进程由 Java 唯一键兜底）
_SETTLED_SIGNALS: "OrderedDict[str, None]" = OrderedDict()
_SETTLED_MAX = 4096

#: 任务召回 ID 登记（error / cancel 终态不走 persist 节点，需要从登记处取回）
_RECALL_REGISTRY: "OrderedDict[int, list[dict[str, Any]]]" = OrderedDict()
_RECALL_MAX = 1024


def reset_for_tests() -> None:
    """清空进程内幂等/召回登记缓存（测试隔离用）。"""
    _SETTLED_SIGNALS.clear()
    _RECALL_REGISTRY.clear()
    _RUNTIME_OVERRIDE.clear()


# ---------------------------------------------------------------------------
# 召回 ID 登记（节点间传递 + 异常/取消终态兜底）
# ---------------------------------------------------------------------------


def remember_recall(task_id: int, items: Sequence[Mapping[str, Any]]) -> None:
    """登记某任务本次实际注入上下文的记忆 ID（仅进程内，有界）。"""
    if not task_id:
        return
    normalized = _normalize_recalled(items)
    _RECALL_REGISTRY.pop(int(task_id), None)
    _RECALL_REGISTRY[int(task_id)] = normalized
    while len(_RECALL_REGISTRY) > _RECALL_MAX:
        _RECALL_REGISTRY.popitem(last=False)


def get_recall(task_id: int) -> list[dict[str, Any]]:
    """读取并复制某任务登记的记忆 ID 列表（不清除；清除用 :func:`clear_recall`）。"""
    return [dict(item) for item in _RECALL_REGISTRY.get(int(task_id), [])]


def clear_recall(task_id: int) -> None:
    _RECALL_REGISTRY.pop(int(task_id), None)


def _normalize_recalled(items: Optional[Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """规整召回列表：只保留合法类型 + 正整数 ID，按出现顺序去重，最多 K 条。"""
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for item in items or ():
        if not isinstance(item, Mapping):
            continue
        memory_type = str(item.get("memory_type") or "").strip()
        if memory_type not in ("agent_memory", "global_memory"):
            continue
        raw_id = item.get("memory_id")
        try:
            memory_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if memory_id <= 0:
            continue
        key = (memory_type, memory_id)
        if key in seen:
            continue
        seen.add(key)
        normalized.append({"memory_type": memory_type, "memory_id": memory_id})
        if len(normalized) >= MAX_FEEDBACK_MEMORIES:
            break
    return normalized


# ---------------------------------------------------------------------------
# 终态信号采集
# ---------------------------------------------------------------------------


def collect_terminal_signal(
    *,
    task_status: str,
    budget_exceeded: bool,
    verify_passed: Optional[bool],
    retried: bool,
    user_corrected: bool,
    user_stopped: bool,
    verify_missing: bool,
    recalled: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Optional[str]:
    """判定终态信号：调用纯函数规则，并在召回记忆存在时把成功升级为 reused。"""
    signal = learning_rules.decide_terminal_signal(
        task_status=task_status,
        budget_exceeded=budget_exceeded,
        verify_passed=verify_passed,
        retried=retried,
        user_corrected=user_corrected,
        user_stopped=user_stopped,
        verify_missing=verify_missing,
    )
    if signal == "task_verified_success" and _normalize_recalled(recalled):
        return "task_reused_success"
    return signal


# ---------------------------------------------------------------------------
# 私有记忆效用落库（agent_memories 直写，乐观锁重试）
# ---------------------------------------------------------------------------


def _as_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(number):
        return default
    return number


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        parsed = None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d"):
                try:
                    parsed = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _days_since(value: Any, *, now: Optional[datetime] = None) -> float:
    parsed = _parse_datetime(value)
    if parsed is None:
        return 0.0
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    days = (current - parsed).total_seconds() / 86400.0
    return max(0.0, days)


async def apply_private_feedback(
    *,
    user_id: int,
    agent_id: int,
    memory_id: int,
    signal: str,
    delta: Optional[float] = None,
    days_since: Optional[float] = None,
    max_retries: int = 3,
    now: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """按确定性规则更新一条私有记忆的效用/计数（版本号乐观锁，冲突重读重试）。

    - 只更新效用列与计数，**不改正文**（§6.1 否决项）；
    - 返回 ``apply_feedback`` 结果（含 utility/confirm_count/...），未找到/重试耗尽返回 None；
    - 直接复用 ``memory`` 模块的引擎/执行器，便于测试注入 SQLite 替身。
    """
    if int(user_id) <= 0 or int(agent_id) <= 0 or int(memory_id) <= 0:
        return None
    from app.core import memory as memory_module  # noqa: WPS433 - 避免模块加载循环

    current_now = now or datetime.now(timezone.utc)
    now_text = current_now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    overrides = getattr(settings, "learning_signal_delta_override_map", {}) or {}

    attempts = max(0, int(max_retries)) + 1
    for _attempt in range(attempts):
        row = await memory_module._afetch_one(
            "SELECT id, version, utility_score, confirm_count, contradict_count, "
            "confidence, last_used_at, updated_at FROM agent_memories "
            "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id "
            "AND is_deleted = 0",
            {
                "memory_id": int(memory_id),
                "user_id": int(user_id),
                "agent_id": int(agent_id),
            },
        )
        if row is None:
            return None
        version = _as_int(row.get("version"), 1)
        current_utility = _as_float(row.get("utility_score"), learning_rules.DEFAULT_UTILITY)
        confirm = _as_int(row.get("confirm_count"), 0)
        contradict = _as_int(row.get("contradict_count"), 0)
        if days_since is None:
            reference = row.get("last_used_at") or row.get("updated_at")
            elapsed_days = _days_since(reference, now=current_now)
        else:
            elapsed_days = max(0.0, _as_float(days_since, 0.0))
        computed = learning_rules.apply_feedback(
            current_utility,
            confirm,
            contradict,
            signal,
            days_since=elapsed_days,
            initial_confidence=row.get("confidence"),
            overrides=overrides,
        )
        if delta is not None:
            # 调用方显式指定 delta 时：绕过权重表，只按同一 clamp/衰减/计数/验证规则应用
            computed = _apply_with_delta(
                current_utility,
                confirm,
                contradict,
                signal,
                float(delta),
                elapsed_days,
                row.get("confidence"),
            )
        updated_rows = await memory_module._aexecute(
            "UPDATE agent_memories SET utility_score = :utility_score, "
            "use_count = use_count + 1, last_used_at = :last_used_at, "
            "confirm_count = :confirm_count, contradict_count = :contradict_count, "
            "verified = :verified, confidence = :confidence, "
            "version = version + 1, updated_at = :updated_at "
            "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id "
            "AND version = :expected_version AND is_deleted = 0",
            {
                "utility_score": computed["utility"],
                "last_used_at": now_text,
                "confirm_count": computed["confirm_count"],
                "contradict_count": computed["contradict_count"],
                "verified": 1 if computed["verified"] else 0,
                "confidence": computed["confidence"],
                "updated_at": now_text,
                "memory_id": int(memory_id),
                "user_id": int(user_id),
                "agent_id": int(agent_id),
                "expected_version": version,
            },
        )
        if updated_rows > 0:
            return computed
        # 乐观锁冲突：重读后重试
    logger.warning(
        "私有记忆效用更新冲突重试耗尽（fail-soft）：user_id=%s agent_id=%s memory_id=%s",
        user_id,
        agent_id,
        memory_id,
    )
    return None


def _apply_with_delta(
    utility: float,
    confirm: int,
    contradict: int,
    signal: str,
    delta: float,
    days_since: float,
    initial_confidence: Any,
) -> dict[str, Any]:
    """显式 delta 应用（内部/测试/反思 memory_updates 复用同一 clamp 规则）。"""
    base = learning_rules.normalize_confidence(
        None if initial_confidence is None else str(initial_confidence)
    )
    current = learning_rules.clamp_utility(utility)
    if signal not in learning_rules.SIGNAL_DELTA:
        raise ValueError(f"未知学习信号：{signal!r}")
    if signal in learning_rules.HARD_EXCLUDE_SIGNALS:
        updated = current
    else:
        updated = learning_rules.apply_decay(
            learning_rules.clamp_utility(current + float(delta)), days_since
        )
    confirms = max(0, int(confirm))
    contradicts = max(0, int(contradict))
    if signal not in learning_rules.HARD_EXCLUDE_SIGNALS:
        if signal in learning_rules.POSITIVE_SIGNALS:
            confirms += 1
        else:
            contradicts += 1
    if contradicts >= 2:
        confidence = "low"
    elif contradicts >= 1:
        confidence = learning_rules.downshift_confidence(base, 1)
    else:
        confidence = base
    return {
        "utility": round(learning_rules.clamp_utility(updated), 3),
        "confirm_count": confirms,
        "contradict_count": contradicts,
        "verified": bool(confirms >= 2 and confirms > contradicts),
        "confidence": confidence,
    }


# ---------------------------------------------------------------------------
# 终态反馈结算（私有直写 + 共享回调 + 事件）
# ---------------------------------------------------------------------------


async def settle_terminal_feedback(
    *,
    task_id: int,
    run_id: str,
    user_id: int,
    agent_id: int,
    task_status: str,
    budget_exceeded: bool = False,
    verify_passed: Optional[bool] = None,
    verify_missing: bool = True,
    retried: bool = False,
    user_corrected: bool = False,
    user_stopped: bool = False,
    recalled: Optional[Sequence[Mapping[str, Any]]] = None,
    attempt_no: int = 0,
) -> Optional[dict[str, Any]]:
    """任务终态结算一条学习信号（至多一条；重复调用幂等）。

    - 开关关闭 → 立即返回 None（零调用零事件）；
    - 私有：逐条直写 ``agent_memories`` 效用列；
    - 共享：把 items 发 Java 回调（``memory_feedback`` + ``global_memories``）；
    - 最后按 best-effort 上报 ``memory_feedback_applied``（仅枚举/计数）。
    """
    if not bool(getattr(settings, "learning_feedback_enabled", False)):
        return None
    if not task_id or not user_id or not agent_id:
        return None

    selected = _normalize_recalled(recalled)
    signal = collect_terminal_signal(
        task_status=task_status,
        budget_exceeded=budget_exceeded,
        verify_passed=verify_passed,
        retried=retried,
        user_corrected=user_corrected,
        user_stopped=user_stopped,
        verify_missing=verify_missing,
        recalled=selected,
    )
    if signal is None:
        return None

    dedupe_key = learning_rules.signal_dedupe_key(
        int(task_id), str(run_id or ""), signal, int(attempt_no or 0)
    )
    if dedupe_key in _SETTLED_SIGNALS:
        logger.debug("学习信号已结算（幂等跳过）：task_id=%s signal=%s", task_id, signal)
        return {"duplicate": True, "signal": signal}
    _SETTLED_SIGNALS[dedupe_key] = None
    while len(_SETTLED_SIGNALS) > _SETTLED_MAX:
        _SETTLED_SIGNALS.popitem(last=False)

    private_items = [item for item in selected if item["memory_type"] == "agent_memory"]
    shared_items = [item for item in selected if item["memory_type"] == "global_memory"]
    overrides = getattr(settings, "learning_signal_delta_override_map", {}) or {}
    delta = learning_rules.effective_signal_delta(signal, overrides)

    applied_private = 0
    for item in private_items:
        try:
            computed = await apply_private_feedback(
                user_id=int(user_id),
                agent_id=int(agent_id),
                memory_id=int(item["memory_id"]),
                signal=signal,
                delta=delta,
            )
            if computed is not None:
                applied_private += 1
        except Exception as exc:  # noqa: BLE001 - 私有落库失败 fail-soft
            logger.warning(
                "私有记忆效用更新失败（fail-soft）：task_id=%s memory_id=%s signal=%s error=%s",
                task_id,
                item["memory_id"],
                signal,
                type(exc).__name__,
            )

    applied_shared = 0
    if shared_items:
        payload = {
            "task_id": int(task_id),
            "run_id": str(run_id or ""),
            "agent_id": int(agent_id),
            "signal": signal,
            "items": [
                {
                    "memory_type": "global_memory",
                    "memory_id": int(item["memory_id"]),
                    "delta": delta,
                }
                for item in shared_items
            ],
        }
        try:
            from app.services.java_callback import get_java_callback_client  # noqa: WPS433

            response = await get_java_callback_client().report_learning_feedback(payload)
            data = (response or {}).get("data") if isinstance(response, Mapping) else None
            if isinstance(data, Mapping):
                applied_shared = max(0, _as_int(data.get("applied"), 0))
                rejected = data.get("rejected")
                if isinstance(rejected, list) and rejected:
                    logger.info(
                        "共享记忆反馈部分被拒：task_id=%s signal=%s rejected=%s",
                        task_id,
                        signal,
                        len(rejected),
                    )
        except Exception as exc:  # noqa: BLE001 - 共享回调失败 fail-soft
            logger.warning(
                "共享记忆反馈回调失败（fail-soft）：task_id=%s signal=%s error=%s",
                task_id,
                signal,
                type(exc).__name__,
            )

    summary = {
        "signal": signal,
        "private_count": len(private_items),
        "shared_count": len(shared_items),
        "applied_private": applied_private,
        "applied_shared": applied_shared,
    }
    try:
        from app.services import semantic_events  # noqa: WPS433

        await semantic_events.emit(
            event_type="memory_feedback_applied",
            task_id=int(task_id),
            run_id=str(run_id or ""),
            semantic_key=(
                f"memory_feedback:{int(task_id)}:{str(run_id or '') or 'no-run'}:{signal}"
            ),
            payload=summary,
        )
    except Exception as exc:  # noqa: BLE001 - 事件只是旁路证据
        logger.warning(
            "memory_feedback_applied 事件上报失败（不影响任务）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )
    logger.info(
        "任务终态学习反馈：task_id=%s signal=%s private=%s/%s shared=%s/%s",
        task_id,
        signal,
        applied_private,
        len(private_items),
        applied_shared,
        len(shared_items),
    )
    return summary


async def apply_targeted_feedback(
    *,
    task_id: int,
    run_id: str,
    user_id: int,
    agent_id: int,
    signal: str,
    items: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """对指定记忆集合应用反馈（LA-2 Reflect ``memory_updates`` 复用通道）。

    与终态信号结算共用同一私有直写/共享回调路径；不写正文、不改非效用列；
    任一步失败 fail-soft；不额外发 ``memory_feedback_applied``（避免与终态信号
    的 semantic_key 冲突，审计由 Java ``memory_feedback`` 与私有行承担）。
    """
    selected = _normalize_recalled(items)
    if not selected or not task_id or not user_id or not agent_id:
        return {"applied_private": 0, "applied_shared": 0, "private_count": 0, "shared_count": 0}
    private_items = [item for item in selected if item["memory_type"] == "agent_memory"]
    shared_items = [item for item in selected if item["memory_type"] == "global_memory"]
    overrides = getattr(settings, "learning_signal_delta_override_map", {}) or {}
    delta = learning_rules.effective_signal_delta(signal, overrides)

    applied_private = 0
    for item in private_items:
        try:
            computed = await apply_private_feedback(
                user_id=int(user_id),
                agent_id=int(agent_id),
                memory_id=int(item["memory_id"]),
                signal=signal,
                delta=delta,
            )
            if computed is not None:
                applied_private += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "定向私有记忆反馈失败（fail-soft）：task_id=%s memory_id=%s signal=%s error=%s",
                task_id,
                item["memory_id"],
                signal,
                type(exc).__name__,
            )

    applied_shared = 0
    if shared_items:
        payload = {
            "task_id": int(task_id),
            "run_id": str(run_id or ""),
            "agent_id": int(agent_id),
            "signal": signal,
            "items": [
                {
                    "memory_type": "global_memory",
                    "memory_id": int(item["memory_id"]),
                    "delta": delta,
                }
                for item in shared_items
            ],
        }
        try:
            from app.services.java_callback import get_java_callback_client  # noqa: WPS433

            response = await get_java_callback_client().report_learning_feedback(payload)
            data = (response or {}).get("data") if isinstance(response, Mapping) else None
            if isinstance(data, Mapping):
                applied_shared = max(0, _as_int(data.get("applied"), 0))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "定向共享记忆反馈回调失败（fail-soft）：task_id=%s signal=%s error=%s",
                task_id,
                signal,
                type(exc).__name__,
            )
    return {
        "signal": signal,
        "applied_private": applied_private,
        "applied_shared": applied_shared,
        "private_count": len(private_items),
        "shared_count": len(shared_items),
    }


# ---------------------------------------------------------------------------
# 显式评价（LA-11 / D1）：Redis 任务→召回记忆映射 + 有用/没用
# ---------------------------------------------------------------------------


def _redis_client() -> Any:
    """惰性获取异步 Redis 客户端（测试可 monkeypatch ``app.core.state.get_redis``）。"""
    from app.core import state as state_module  # noqa: WPS433

    return state_module.get_redis()


async def remember_recall_redis(
    task_id: int,
    recalled: Optional[Sequence[Mapping[str, Any]]],
) -> None:
    """把任务本次注入上下文的记忆 ID 写入 Redis（显式评价时回查；fail-soft）。"""
    if not task_id or not bool(getattr(settings, "learning_feedback_enabled", False)):
        return
    items = _normalize_recalled(recalled)
    if not items:
        return
    try:
        client = _redis_client()
        await client.set(
            RECALL_MAPPING_KEY.format(task_id=int(task_id)),
            json.dumps(items, ensure_ascii=False, separators=(",", ":")),
            ex=TASK_MEMORY_REDIS_TTL_SECONDS,
        )
    except Exception as exc:  # noqa: BLE001 - 显式评价附属能力，不阻断任务
        logger.warning(
            "召回记忆映射写入 Redis 失败（fail-soft）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )


async def read_task_recall(task_id: int) -> list[dict[str, Any]]:
    """读取任务召回记忆映射（Redis → 规整后的 ``[{memory_type, memory_id}]``）。"""
    if not task_id:
        return []
    try:
        raw = await _redis_client().get(RECALL_MAPPING_KEY.format(task_id=int(task_id)))
    except Exception as exc:  # noqa: BLE001 - Redis 不可用按无映射处理
        logger.warning(
            "读取任务召回记忆映射失败（fail-soft）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )
        return []
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return _normalize_recalled(parsed)


async def _read_feedback_mark(task_id: int) -> Optional[dict[str, Any]]:
    try:
        raw = await _redis_client().get(EXPLICIT_FEEDBACK_KEY.format(task_id=int(task_id)))
    except Exception:  # noqa: BLE001
        return None
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def apply_explicit_feedback(
    *,
    task_id: int,
    user_id: int,
    agent_id: int,
    useful: bool,
    run_id: str = "",
) -> dict[str, Any]:
    """任务完成后的显式「有用 / 没用」评价（LA-11 / D1）。

    - 开关 ``learning_feedback_enabled=false`` → disabled（零写入零事件）；
    - 读取任务召回记忆映射（Redis，TTL 7 天）；无映射 → no_recall；
    - 同任务显式评价只结算一次（Redis 标记先到先得；重复返回 duplicate=true）；
    - 私有直写 / 共享回调复用 ``apply_targeted_feedback`` 通道，不写正文；
    - 事件 ``memory_feedback_applied`` 仅上报枚举/计数。
    """
    signal = "explicit_positive" if useful else "explicit_negative"
    summary: dict[str, Any] = {
        "task_id": int(task_id or 0),
        "signal": signal,
        "applied": 0,
        "private_count": 0,
        "shared_count": 0,
        "duplicate": False,
        "disabled": False,
        "no_recall": False,
    }
    if not bool(getattr(settings, "learning_feedback_enabled", False)):
        summary["signal"] = ""
        summary["disabled"] = True
        return summary
    if task_id <= 0 or user_id <= 0 or agent_id <= 0:
        summary["no_recall"] = True
        return summary

    existing = await _read_feedback_mark(task_id)
    if existing is not None:
        summary["signal"] = str(existing.get("signal") or signal)
        summary["duplicate"] = True
        return summary

    recalled = await read_task_recall(task_id)
    private_count = sum(1 for item in recalled if item["memory_type"] == "agent_memory")
    shared_count = sum(1 for item in recalled if item["memory_type"] == "global_memory")
    if not recalled:
        summary["no_recall"] = True
        return summary

    applied = await apply_targeted_feedback(
        task_id=int(task_id),
        run_id=str(run_id or ""),
        user_id=int(user_id),
        agent_id=int(agent_id),
        signal=signal,
        items=recalled,
    )
    summary.update(
        {
            "applied": int(applied.get("applied_private", 0))
            + int(applied.get("applied_shared", 0)),
            "private_count": private_count,
            "shared_count": shared_count,
        }
    )
    mark_payload = {
        **summary,
        "useful": bool(useful),
        "signal": signal,
    }
    try:
        await _redis_client().set(
            EXPLICIT_FEEDBACK_KEY.format(task_id=int(task_id)),
            json.dumps(mark_payload, ensure_ascii=False, separators=(",", ":")),
            ex=TASK_MEMORY_REDIS_TTL_SECONDS,
        )
    except Exception as exc:  # noqa: BLE001 - 幂等标记失败仅告警
        logger.warning(
            "显式评价幂等标记写入失败（fail-soft）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )
    try:
        from app.services import semantic_events  # noqa: WPS433

        await semantic_events.emit(
            event_type="memory_feedback_applied",
            task_id=int(task_id),
            run_id=str(run_id or ""),
            semantic_key=(
                f"memory_feedback:{int(task_id)}:{str(run_id or '') or 'no-run'}:{signal}"
            ),
            payload={
                "signal": signal,
                "private_count": private_count,
                "shared_count": shared_count,
                "applied_private": int(applied.get("applied_private", 0)),
                "applied_shared": int(applied.get("applied_shared", 0)),
            },
        )
    except Exception as exc:  # noqa: BLE001 - 旁路事件
        logger.warning(
            "显式评价事件上报失败（不影响任务）：task_id=%s error=%s",
            task_id,
            type(exc).__name__,
        )
    logger.info(
        "任务显式评价：task_id=%s signal=%s private=%s/%s shared=%s/%s",
        task_id,
        signal,
        applied.get("applied_private", 0),
        private_count,
        applied.get("applied_shared", 0),
        shared_count,
    )
    return summary


# ---------------------------------------------------------------------------
# 效用衰减定时作业（LA-15）：私有记忆（Python 直写；共享由 Java 作业处理）
# ---------------------------------------------------------------------------


async def decay_private_utilities(
    *,
    now: Optional[datetime] = None,
    min_days: float = 1.0,
    max_rows: int = 1000,
    max_retries: int = 2,
) -> dict[str, Any]:
    """对 ``agent_memories`` 应用相对中性值 0.5 的 90 天半衰期衰减（幂等可重入）。

    - 以 ``updated_at`` 为上次结算时间；仅处理距上次更新 ≥ ``min_days`` 天的行；
    - 衰减后写回 ``utility_score`` 并刷新 ``updated_at``（下次从新基线继续），
      所有更新带 ``version`` 乐观锁重试；不改正文/计数/置信度；
    - 调用方（Java 定时作业经内部端点）负责开关与调度；本函数零 LLM。
    """
    if int(max_rows or 0) <= 0:
        return {"scanned": 0, "updated": 0, "skipped": 0}
    from app.core import memory as memory_module  # noqa: WPS433

    current_now = now or datetime.now(timezone.utc)
    now_text = current_now.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    rows = await memory_module._afetch_all(
        "SELECT id, user_id, agent_id, version, utility_score, updated_at "
        "FROM agent_memories WHERE is_deleted = 0 "
        "AND utility_score IS NOT NULL "
        "AND ABS(utility_score - 0.5) > 0.0005 "
        "ORDER BY id ASC LIMIT :limit",
        {"limit": max(1, int(max_rows))},
    )
    scanned = len(rows)
    updated = 0
    skipped = 0
    for row in rows:
        elapsed = _days_since(row.get("updated_at"), now=current_now)
        if elapsed < float(min_days):
            skipped += 1
            continue
        current_utility = learning_rules.clamp_utility(
            _as_float(row.get("utility_score"), learning_rules.DEFAULT_UTILITY)
        )
        decayed = round(
            learning_rules.clamp_utility(
                learning_rules.apply_decay(current_utility, elapsed)
            ),
            3,
        )
        if abs(decayed - current_utility) < 0.0005:
            skipped += 1
            continue
        memory_id = int(row.get("id") or 0)
        user_id = int(row.get("user_id") or 0)
        agent_id = int(row.get("agent_id") or 0)
        expected_version = _as_int(row.get("version"), 1)
        changed = False
        for _attempt in range(max(0, int(max_retries)) + 1):
            affected = await memory_module._aexecute(
                "UPDATE agent_memories SET utility_score = :utility_score, "
                "version = version + 1, updated_at = :updated_at "
                "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id "
                "AND version = :expected_version AND is_deleted = 0",
                {
                    "utility_score": decayed,
                    "updated_at": now_text,
                    "memory_id": memory_id,
                    "user_id": user_id,
                    "agent_id": agent_id,
                    "expected_version": expected_version,
                },
            )
            if affected > 0:
                changed = True
                break
            expected_version += 1
        if changed:
            updated += 1
        else:
            skipped += 1
    logger.info("私有记忆效用衰减：scanned=%s updated=%s skipped=%s", scanned, updated, skipped)
    return {"scanned": scanned, "updated": updated, "skipped": skipped}


# ---------------------------------------------------------------------------
# 自动降级运行时覆盖（LA-15）：读取 Java 作业写入 Redis 的 override
# ---------------------------------------------------------------------------


async def refresh_runtime_override() -> dict[str, Any]:
    """异步刷新运行时降级覆盖（fail-soft：Redis 不可用时保持上次缓存）。"""
    try:
        raw = await _redis_client().get(RUNTIME_OVERRIDE_KEY)
    except Exception:  # noqa: BLE001
        return dict(_RUNTIME_OVERRIDE)
    _RUNTIME_OVERRIDE.clear()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, Mapping):
        return {}
    utility_mode = str(parsed.get("utility_rerank_mode") or "").strip().lower()
    hybrid_mode = str(parsed.get("hybrid_mode") or "").strip().lower()
    if utility_mode in ("shadow", "off"):
        _RUNTIME_OVERRIDE["utility_rerank_mode"] = utility_mode
    if hybrid_mode in ("shadow", "off"):
        _RUNTIME_OVERRIDE["hybrid_mode"] = hybrid_mode
    for key in ("reason", "degraded_at"):
        if parsed.get(key) is not None:
            _RUNTIME_OVERRIDE[key] = parsed.get(key)
    return dict(_RUNTIME_OVERRIDE)


def get_runtime_override() -> dict[str, Any]:
    """返回当前生效的运行时降级覆盖（进程内缓存；空 dict = 未降级）。"""
    return dict(_RUNTIME_OVERRIDE)


# ---------------------------------------------------------------------------
# 召回排序变体分桶（LA-06）
# ---------------------------------------------------------------------------


def task_ranking_bucket(task_id: int) -> int:
    """稳定分桶：``sha256(str(task_id)) % 100``（同一任务跨重试稳定）。"""
    digest = hashlib.sha256(str(int(task_id)).encode("utf-8")).hexdigest()
    return int(digest, 16) % 100


def resolve_recall_ranking(task_id: int) -> dict[str, Any]:
    """根据开关与分桶解析本次召回的有效排序变体。

    返回 ``{effective, compare, assigned, mode}``：
    - ``learning_feedback_enabled=false`` 或 ``mode=off`` → effective=baseline，无对比；
    - 未命中灰度桶（bucket >= rollout_percent）→ effective=baseline；
    - ``shadow`` → effective=baseline（注入基线），compare=True（另算 utility 做诊断）；
    - ``enforce`` → effective=utility（真生效）。
    """
    enabled = bool(getattr(settings, "learning_feedback_enabled", False))
    mode = str(getattr(settings, "memory_utility_rerank_mode", "shadow") or "shadow").lower()
    if mode not in ("off", "shadow", "enforce"):
        mode = "shadow"
    # LA-15 自动降级：运行时覆盖要求 shadow 时，enforce 立即按 shadow 行为执行（先记录对比、仍注入基线）
    if mode == "enforce" and _RUNTIME_OVERRIDE.get("utility_rerank_mode") == "shadow":
        mode = "shadow"
    if not enabled or mode == "off":
        return {"effective": "baseline", "compare": False, "assigned": "baseline", "mode": mode}
    percent = _as_int(getattr(settings, "memory_utility_rollout_percent", 100), 100)
    percent = max(0, min(100, percent))
    assigned = "utility" if task_ranking_bucket(task_id) < percent else "baseline"
    if assigned != "utility":
        return {"effective": "baseline", "compare": False, "assigned": assigned, "mode": mode}
    if mode == "enforce":
        return {"effective": "utility", "compare": False, "assigned": assigned, "mode": mode}
    return {"effective": "baseline", "compare": True, "assigned": assigned, "mode": mode}
