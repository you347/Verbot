"""本文件用途
------------
Python 语义事件上报 helper（WB-3d / AG-6 D5/D8/D9）：把 Python 侧已经发生的
工具/权限/校验/完成/checkpoint/clarify/steer/error 动作，按
``contracts/events/canonical-events.yaml`` 的 canonical 类型与 ``semantic_key``
写入 Java ``task_events``（经 ``POST /api/v1/callback/events``），**不直连 MySQL**。

依据契约
--------
- ``contracts/events/canonical-events.yaml``（L1，event_name / producer / critical /
  payload_required / semantic_key 形状）
- ``contracts/openapi/java-api.yaml`` ``POST /api/v1/callback/events``（WB-3b）：
  ``mode=critical``（缺省，单批单事务）与 ``mode=best_effort``（显式，仅非关键事件）；
  单事件 payload ≤16KB、整批 ≤64 条 / ≤256KB；超限拒绝，不静默截断。
- ``doc/电子规划/ag/AG-WaveB2-派发说明.md`` §5.1 W-D7（已签）：
  沿用 ``java_callback`` 现有失败语义；非关键 best-effort；关键事件在 WB-3c/3d
  验收后切 fail-closed；**本批不新增 config flag**。
- ``doc/电子规划/ag/cards/WB-3d-PY-SEMANTIC-EVENTS.md`` §1/§3。

口径
----
- ``event_id`` 必须跨重试稳定：``evt-<sha256(producer|event_type|semantic_key) 前 32hex>``；
  ``semantic_key`` 由调用方构造，禁止随机数/时间戳。
- payload 只放引用/长度/哈希/枚举：不放命令原文、文件正文、密钥、可重放 token。
- 失败隔离：``emit`` 默认 best-effort（只记日志、返回 ``False``），不得掩盖工具/任务
  原始错误；``fail_closed=True`` 才向上抛（W-D7 验收后关键事件切换点）。
- 本模块**不发 WS、不写业务表**；事件不是第二真源，只是可追溯证据。

实现状态
--------
WB-3d 真实实现；单测用 fake Java callback 捕获批次，不依赖真后端。
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

__all__ = [
    "MAX_BATCH_BYTES",
    "MAX_BATCH_EVENTS",
    "MAX_PAYLOAD_BYTES",
    "MAX_SEMANTIC_KEY_CHARS",
    "PRODUCER",
    "PYTHON_EVENT_SPECS",
    "EventSpec",
    "MissingPayloadKey",
    "PayloadTooLarge",
    "SemanticEventError",
    "UnknownEventType",
    "build_event",
    "compute_event_id",
    "emit",
    "emit_batch",
    "reset_for_tests",
]

#: 生产者（与 canonical-events.yaml / Java EventRegistry.Producer.PYTHON 一致）
PRODUCER = "python"

#: 单事件 payload 上限（UTF-8 字节；与 Java EventIngestService 一致）
MAX_PAYLOAD_BYTES = 16 * 1024

#: 单批事件数 / 整批 payload 上限（WB-3a D5）
MAX_BATCH_EVENTS = 64
MAX_BATCH_BYTES = 256 * 1024

#: semantic_key 上限（Java EventIngestService.SEMANTIC_KEY_MAX_CHARS）
MAX_SEMANTIC_KEY_CHARS = 256

#: run_id / correlation_id 上限（Java 校验）
MAX_RUN_ID_CHARS = 36
MAX_CORRELATION_ID_CHARS = 64

#: 事件 schema 主版本（新事件必须为 1）
SCHEMA_VERSION = 1


class SemanticEventError(Exception):
    """语义事件构造/上报失败基类（调用方 bug 或契约不满足；不会静默放行）。"""


class UnknownEventType(SemanticEventError):
    """事件类型不在 WB-3d 已支持的 Python canonical 集合内。"""


class MissingPayloadKey(SemanticEventError):
    """payload 缺少契约要求的必填键。"""


class PayloadTooLarge(SemanticEventError):
    """payload 超过 16KB（拒绝，不静默截断）。"""


@dataclass(frozen=True)
class EventSpec:
    """``contracts/events/canonical-events.yaml`` 中 Python 事件的只读镜像。"""

    event_type: str
    critical: bool
    payload_required: tuple[str, ...]
    sensitivity: str = "public"


#: WB-3d 上报的 Python 事件白名单（逐条对齐 canonical-events.yaml；未登记一律拒绝）。
#:
#: 说明：不在本表的事件类型即使已登记（如 ``message_ws_only``）
#: 也不允许由本 helper 发送 —— 防止实现卡私自扩展 producer 职责。
PYTHON_EVENT_SPECS: dict[str, EventSpec] = {
    "tool_call_started": EventSpec(
        "tool_call_started", True, ("step_order", "tool", "tool_call_id")
    ),
    "tool_call_blocked": EventSpec(
        "tool_call_blocked", True, ("step_order", "tool", "tool_call_id", "reason_code")
    ),
    "permission_requested": EventSpec(
        "permission_requested", True, ("request_id", "tool", "risk")
    ),
    "permission_decided": EventSpec(
        "permission_decided", True, ("request_id", "decision")
    ),
    "verification_result": EventSpec(
        "verification_result", True, ("step_order", "tool", "tool_call_id", "mode", "status")
    ),
    "completion_decided": EventSpec(
        "completion_decided", True, ("completed", "blockers_count")
    ),
    "checkpoint_saved": EventSpec(
        "checkpoint_saved", True, ("thread_id", "node", "interrupted")
    ),
    "checkpoint_resumed": EventSpec(
        "checkpoint_resumed", True, ("thread_id", "resume_kind")
    ),
    # H3-02：waiting_input 重挂成功后上报（producer=python）。payload 只含
    # recovery_id 与 divergences（重挂观察到的偏差枚举列表，正常为空），
    # **不得**带卡片正文/槽位值/工具参数/密钥。
    "run_recovered": EventSpec(
        "run_recovered", True, ("recovery_id", "divergences")
    ),
    "clarify_requested": EventSpec(
        "clarify_requested", True, ("card_id", "round", "message_id"), "conversation"
    ),
    "clarify_resumed": EventSpec(
        "clarify_resumed", True, ("card_id", "decision_kind", "message_id"), "conversation"
    ),
    "clarify_degraded": EventSpec(
        "clarify_degraded", True, ("card_id", "round", "reason_code")
    ),
    "steer_submitted": EventSpec(
        "steer_submitted", True, ("client_message_id", "queue_id", "accepted")
    ),
    "steer_applied": EventSpec(
        "steer_applied", True, ("queue_id", "client_message_id", "at_step")
    ),
    "steer_dropped": EventSpec(
        "steer_dropped", True, ("queue_id", "reason_code")
    ),
    "steer_rejected": EventSpec(
        "steer_rejected", True, ("client_message_id", "reason_code")
    ),
    "error_raised": EventSpec(
        "error_raised",
        True,
        ("phase", "error_code", "error_class", "message_chars", "message_sha256"),
    ),
    # K2-MEMORY（AA-13/AA-16）：记忆召回注入。payload 只有条数/耗时/来源枚举，
    # 记忆正文只进 system prompt，**不得**进入事件；旁路可观测、失败不阻断任务 → 非关键。
    "memory_recalled": EventSpec(
        "memory_recalled",
        False,
        ("private_count", "shared_count", "latency_ms", "source"),
    ),
    # LA-1（学习与适应）：终态记忆反馈结算。payload 只含枚举与计数，
    # 禁止记忆正文、ID 列表、内容摘要；旁路可观测、失败不阻断任务 → 非关键。
    "memory_feedback_applied": EventSpec(
        "memory_feedback_applied",
        False,
        ("signal", "private_count", "shared_count", "applied_private", "applied_shared"),
    ),
    # LA-2（学习与适应）：任务终态 Reflect 完成（每任务最多一次）。payload 只含
    # 枚举/计数/布尔；旁路可观测 → 非关键。
    "reflection_completed": EventSpec(
        "reflection_completed",
        False,
        ("lessons_count", "updates_count", "skill_draft", "skipped_reason"),
    ),
    # W3.3/W8.4：上下文压缩。payload 只有压缩前/后字符数、被替换条数与策略名，
    # **不得**带消息正文/prompt 片段/工具参数/密钥；旁路可观测、失败不阻断任务 → 非关键。
    "context_compacted": EventSpec(
        "context_compacted",
        False,
        ("before_chars", "after_chars", "dropped_messages", "strategy"),
    ),
    # Agent 级 token 预算：只有计数与策略名，不含正文/消息内容；旁路可观测 → 非关键。
    "context_budget_applied": EventSpec(
        "context_budget_applied",
        False,
        (
            "before_tokens",
            "after_tokens",
            "max_context_tokens",
            "summarized_messages",
            "dropped_messages",
            "strategy",
        ),
    ),
}

#: 进程内已成功发送的 event_id（避免同节点重放/重试重复 HTTP；Java 侧仍按 event_id 幂等）。
#: 只记录**成功**发送的批次：失败后允许重试（W-D7 best-effort）。
_sent_event_ids: OrderedDict[str, None] = OrderedDict()
_SENT_CACHE_MAX = 4096


def compute_event_id(event_type: str, semantic_key: str, *, producer: str = PRODUCER) -> str:
    """稳定 event_id：``evt-<sha256(producer|event_type|semantic_key) 前 32hex>``。"""
    digest = hashlib.sha256(
        f"{producer}|{event_type}|{semantic_key}".encode("utf-8")
    ).hexdigest()
    return f"evt-{digest[:32]}"


def _payload_size(payload: Mapping[str, Any]) -> int:
    """payload 规范化 JSON 的 UTF-8 字节数（与 Java 序列化口径一致，不截断）。"""
    encoded = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )
    return len(encoded.encode("utf-8"))


def build_event(
    *,
    event_type: str,
    task_id: int,
    semantic_key: str,
    payload: Optional[Mapping[str, Any]] = None,
    run_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    actor: str = PRODUCER,
    occurred_at: Optional[datetime] = None,
) -> dict[str, Any]:
    """校验并构造一条 canonical 事件（snake_case，可直接交给 Java ingest）。

    Raises:
        UnknownEventType: 类型不在 :data:`PYTHON_EVENT_SPECS`。
        MissingPayloadKey: 缺少契约必填 payload 键。
        PayloadTooLarge: 单事件 payload 超过 16KB。
        SemanticEventError: task_id/semantic_key/run_id/correlation_id 非法或
            payload 不可 JSON 序列化。
    """
    spec = PYTHON_EVENT_SPECS.get(str(event_type or "").strip())
    if spec is None:
        raise UnknownEventType(f"未登记/未支持的 Python 事件类型：{event_type!r}")

    try:
        tid = int(task_id)
    except (TypeError, ValueError) as exc:
        raise SemanticEventError("task_id 必须是正整数（canonical 事件必须 task-scoped）") from exc
    if tid <= 0:
        raise SemanticEventError("task_id 必须是正整数（canonical 事件必须 task-scoped）")

    key = str(semantic_key or "").strip()
    if not key:
        raise SemanticEventError("semantic_key 不能为空（event_id 依赖它跨重试稳定）")
    if len(key) > MAX_SEMANTIC_KEY_CHARS:
        raise SemanticEventError(
            f"semantic_key 超过 {MAX_SEMANTIC_KEY_CHARS} 字符（实际 {len(key)}）"
        )
    if any(ch.isspace() for ch in key):
        raise SemanticEventError("semantic_key 不允许包含空白（避免不稳定/不可查询）")

    payload_map: dict[str, Any] = dict(payload or {})
    missing = [name for name in spec.payload_required if payload_map.get(name) is None]
    if missing:
        raise MissingPayloadKey(
            f"事件 {spec.event_type} 缺少必填 payload 键：{','.join(missing)}"
        )
    try:
        size = _payload_size(payload_map)
    except (TypeError, ValueError) as exc:
        raise SemanticEventError(
            f"payload 必须是 JSON 可序列化的引用/长度/hash/枚举：{type(exc).__name__}"
        ) from exc
    if size > MAX_PAYLOAD_BYTES:
        raise PayloadTooLarge(
            f"事件 payload 超过 {MAX_PAYLOAD_BYTES} 字节（实际 {size}）：{spec.event_type}"
        )

    run = str(run_id or "").strip()
    if run and len(run) > MAX_RUN_ID_CHARS:
        raise SemanticEventError(f"run_id 不能超过 {MAX_RUN_ID_CHARS} 字符")
    correlation = str(correlation_id or "").strip()
    if correlation and len(correlation) > MAX_CORRELATION_ID_CHARS:
        raise SemanticEventError(
            f"correlation_id 不能超过 {MAX_CORRELATION_ID_CHARS} 字符"
        )

    occurred = occurred_at or datetime.now(timezone.utc)
    event: dict[str, Any] = {
        "event_id": compute_event_id(spec.event_type, key),
        "semantic_key": key,
        "event_type": spec.event_type,
        "schema_version": SCHEMA_VERSION,
        "task_id": tid,
        "actor": actor,
        "occurred_at": occurred.isoformat(timespec="milliseconds"),
        "payload": payload_map,
    }
    if run:
        event["run_id"] = run
    if correlation:
        event["correlation_id"] = correlation
    return event


def _remember_sent(event_ids: Sequence[str]) -> None:
    for event_id in event_ids:
        _sent_event_ids[event_id] = None
        _sent_event_ids.move_to_end(event_id)
    while len(_sent_event_ids) > _SENT_CACHE_MAX:
        _sent_event_ids.popitem(last=False)


def _batch_mode(events: Sequence[Mapping[str, Any]]) -> str:
    """关键事件走 critical；全部非关键才允许 best_effort（W-D7 / D5）。"""
    critical = any(
        PYTHON_EVENT_SPECS[str(event.get("event_type"))].critical for event in events
    )
    return "critical" if critical else "best_effort"


async def _post_batch(events: Sequence[dict[str, Any]]) -> bool:
    """调 Java 批量端点（复用 java_callback 的重试/死信/Effect 队列语义）。"""
    if not events:
        return False
    if len(events) > MAX_BATCH_EVENTS:
        raise SemanticEventError(
            f"单批事件数不能超过 {MAX_BATCH_EVENTS}（实际 {len(events)}）"
        )
    total_bytes = 0
    for event in events:
        payload = event.get("payload") or {}
        total_bytes += _payload_size(payload)
    if total_bytes > MAX_BATCH_BYTES:
        raise SemanticEventError(
            f"整批 payload 不能超过 {MAX_BATCH_BYTES} 字节（实际 {total_bytes}）"
        )

    from app.services import java_callback  # noqa: WPS433 - 惰性导入，测试可替换

    client = java_callback.get_java_callback_client()
    reporter = getattr(client, "report_events", None)
    if reporter is None:
        # 旧测试假件/未升级客户端：静默跳过（best-effort，不影响任务）。
        logger.debug("Java 回调客户端未实现 report_events，语义事件跳过（best-effort）")
        return False

    response = await reporter(list(events), mode=_batch_mode(events))
    data = response.get("data") if isinstance(response, Mapping) else None
    if isinstance(data, Mapping):
        accepted = int(data.get("accepted") or 0)
        duplicates = int(data.get("duplicates") or 0)
        rejected = int(data.get("rejected") or 0)
        if rejected and accepted + duplicates == 0:
            logger.warning(
                "语义事件批次被全部拒绝（best-effort 不重试）：rejected=%s", rejected
            )
            return False
    return True


async def emit_batch(
    events: Sequence[dict[str, Any]],
    *,
    fail_closed: bool = False,
) -> bool:
    """上报一批已构造事件（默认 best-effort）。

    调用方应优先用 :func:`emit`（自动校验/构造/去重）。本函数供批量场景与测试。
    失败时默认只记日志并返回 ``False``；``fail_closed=True`` 时向上抛。
    """
    payload = [dict(event) for event in events]
    try:
        for event in payload:
            spec = PYTHON_EVENT_SPECS.get(str(event.get("event_type")))
            if spec is None:
                raise UnknownEventType(
                    f"未登记/未支持的 Python 事件类型：{event.get('event_type')!r}"
                )
            if not event.get("event_id") or not event.get("semantic_key"):
                raise SemanticEventError("事件必须带 event_id 与 semantic_key")
        to_send = [
            event for event in payload if str(event.get("event_id")) not in _sent_event_ids
        ]
        if not to_send:
            return True
        ok = await _post_batch(to_send)
        if ok:
            _remember_sent([str(event["event_id"]) for event in to_send])
        return ok
    except Exception as exc:  # noqa: BLE001 - best-effort 不阻断任务；fail_closed 才上抛
        logger.warning(
            "语义事件上报失败（不影响任务）：types=%s error=%s",
            ",".join(str(event.get("event_type")) for event in payload) or "<empty>",
            type(exc).__name__,
        )
        if fail_closed:
            raise
        return False


async def emit(
    *,
    event_type: str,
    task_id: int,
    semantic_key: str,
    payload: Optional[Mapping[str, Any]] = None,
    run_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
    occurred_at: Optional[datetime] = None,
    fail_closed: bool = False,
) -> bool:
    """构造并上报一条语义事件；默认 best-effort，失败不得掩盖原始错误。

    Args:
        event_type: :data:`PYTHON_EVENT_SPECS` 中的 canonical 类型。
        task_id: 任务 ID（canonical 事件必须 task-scoped）。
        semantic_key: 跨重试稳定的语义键（禁止随机数/时间戳）。
        payload: 只放引用/长度/hash/枚举；≤16KB。
        run_id: Java ``task_runs.run_id``（可选，≤36 字符）。
        correlation_id: 关联 ID（可选，≤64 字符）。
        occurred_at: 产生时间（可选；不参与排序/幂等）。
        fail_closed: W-D7 验收后关键事件的切换点；本批调用方不传（保持 best-effort）。

    Returns:
        ``True`` = 已交给 Java（或本次进程内已成功发送过同一 event_id）；
        ``False`` = 校验失败/上报失败（已记日志，未阻断调用方）。
    """
    try:
        event = build_event(
            event_type=event_type,
            task_id=task_id,
            semantic_key=semantic_key,
            payload=payload,
            run_id=run_id,
            correlation_id=correlation_id,
            occurred_at=occurred_at,
        )
    except Exception as exc:  # noqa: BLE001 - 构造失败同样不得拖垮任务
        logger.warning(
            "语义事件构造失败（不影响任务）：type=%s task_id=%s error=%s",
            event_type,
            task_id,
            type(exc).__name__,
        )
        if fail_closed:
            raise
        return False
    return await emit_batch([event], fail_closed=fail_closed)


def reset_for_tests() -> None:
    """清空进程内已发送缓存（测试隔离用；生产无需调用）。"""
    _sent_event_ids.clear()