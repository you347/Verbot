"""本文件用途
------------
运行中插话（steer）后端模块：原子 drain + ReAct 步骤边界注入协议 + 临界区 pending +
``maxSteerPerRun=5`` 计数 + ``replanHint`` + ``injectedAt``（SE-7B 动作 1）。

是什么
------
用户在任务运行中经 ``POST /api/v1/tasks/{task_id}/steer`` 提交插话（Java 转发本进程
``POST /api/v1/tasks/{task_id}/steer``），本模块只把插话**暂存**在进程内缓冲；
真正的上下文注入发生在 ReAct 循环的**步骤边界**（两个 turn 之间），由主控 G3 按
报告 §4 的 hook 规格接线 ``_call_llm_for_reply`` 调用 :func:`inject_at_boundary`。
**禁止 mid-streaming-token 注入**：本模块从不触碰正在流式生成的 token。

依据契约
--------
- ``contracts/openapi/java-api.yaml`` / ``python-internal.yaml`` ``/api/v1/tasks/{task_id}/steer``：
  request ``{client_message_id, queue_id, version, session_id, payload}`` →
  response ``{ok, accepted, pending?, reason?, at_step?}``。
- ``contracts/ws/events.md`` §5.3 SE 扩展段（SE-0 冻结，**不新增 WS 事件**）：
  插话生效 = 既有 ``conversation_message``，``role=user`` 且
  ``metadata={steered:true, queueId, atStep}``（camelCase 三键，实现卡不得改名）。
- ``doc/架构决策记录.md`` **D58**（§16.8）/ §六 Redis 键：
  ``steer:{task_id}:{client_message_id}`` SETNX + TTL 7d（同 id 幂等，返回首次结果）；
  ``steer:count:{task_id}`` INCR 上限 5、run 结束 DEL（超限 reason="建议新建任务"）。
- ``doc/电子规划/se/cards/SE-7B-STEER-BE.md`` 动作 1 / V-1~V-9。

边界与铁律
----------
- **零 LLM**：插话是上下文拼接，不为判定额外调用模型（模块内无模型/LLM 依赖 import）。
- **零新 WS 事件**：APPLIED 只走既有 ``_emit_conversation_message``（``steered`` metadata）。
- **run fail/cancel 不清前端队列**：本模块只在 run 结束返回 ``degraded``（未注入的 queueId），
  由前端把 steering 降级回 queued 正常 flush；**不自动重发**。
- **进程态缓冲 + Redis 幂等/计数**：待注入缓冲与 ``orchestrator._running_tasks`` 同为
  **本进程**运行态（D51 多进程镜像默认关闭）；Redis 只承载跨请求幂等与上限计数。
- 单测全部经 :class:`SteerDeps` 注入假件（Redis / 发射 / 运行态探测 / 时钟），
  不需要真 Redis / WS / 模型；真后端 E2E 属主控 G3。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Optional

from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

__all__ = [
    "MAX_STEER_PER_RUN",
    "REJECT_REASON_NEW_TASK",
    "STEER_COUNT_KEY",
    "STEER_IDEM_KEY",
    "STEER_TTL_SECONDS",
    "SteerDeps",
    "SteerItem",
    "SteerRun",
    "buffered",
    "context_message",
    "critical_section",
    "drain",
    "end_run",
    "ensure_run",
    "inject_at_boundary",
    "is_critical",
    "replan_hint",
    "consume_replan_hint",
    "reset_all",
    "submit_steer",
]

# ---------------------------------------------------------------------------
# 常量（数值/键形全部来自 D58 §六 与卡面，冻结）
# ---------------------------------------------------------------------------

#: 单 run 插话上限；第 6 次拒绝（V-7）。
MAX_STEER_PER_RUN = 5

#: 超限拒绝文案（契约冻结：java-api.yaml / python-internal.yaml 同文）。
REJECT_REASON_NEW_TASK = "建议新建任务"

#: 幂等键（SETNX，同 client_message_id 返回首次结果）。
STEER_IDEM_KEY = "steer:{task_id}:{client_message_id}"

#: 单 run 计数键（INCR；run 结束 DEL；兜底 TTL 7d）。
STEER_COUNT_KEY = "steer:count:{task_id}"

#: 幂等/计数 TTL：与 clarify breadcrumb 对齐（7 天，D58）。
STEER_TTL_SECONDS = 7 * 24 * 3600

#: 缓冲项状态机：queued →(drain)→ steering →(注入成功)→ injected；run 结束未注入 → dropped。
STATUS_QUEUED = "queued"
STATUS_STEERING = "steering"
STATUS_INJECTED = "injected"
STATUS_DROPPED = "dropped"

#: 「首次处理中」占位（SETNX 先占位、算完再覆盖为首次结果）。
_PENDING_MARKER = "__steer_pending__"


# ---------------------------------------------------------------------------
# 依赖注入（单测全程 mock：Redis / WS 发射 / 运行态探测 / 时钟）
# ---------------------------------------------------------------------------


@dataclass
class SteerDeps:
    """steer 的全部外部副作用入口；``None`` = 用真实实现（惰性导入）。

    单测传假实现即可完整覆盖 drain 原子性 / 幂等 / 临界区 / 上限 / run 结束降级，
    不需要 Redis / WS / 真编排器。
    """

    #: ``get_redis()`` → Redis 异步客户端（幂等键/计数）。
    get_redis: Optional[Callable[[], Any]] = None
    #: ``emit_message(state, *, role, content, metadata)`` → WS ``conversation_message``。
    emit_message: Optional[Callable[..., Awaitable[None]]] = None
    #: ``is_running(task_id) -> bool`` → 该任务是否在本进程运行中（默认查 ``_running_tasks``）。
    is_running: Optional[Callable[[int], bool]] = None
    #: 时钟（``injectedAt``/``receivedAt`` 记录用；测试可固定）。
    now: Callable[[], float] = time.time


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class SteerItem:
    """一条插话（outbox 队列项的服务端镜像）。

    ``seq`` 是**到达序**（缓冲内单调），``at_step`` 是**实际注入步**（injectedAt），
    两者分离：steer 可乱序取（按 queueId 指定），先到的项可能后注入（V-9）。
    """

    task_id: int
    client_message_id: str
    queue_id: str
    version: int
    text: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    session_id: str = ""
    seq: int = 0
    status: str = STATUS_QUEUED
    #: 实际注入步（drain 时由边界步号写入；**不是** seq）。
    at_step: Optional[int] = None
    received_at: float = 0.0
    injected_at: Optional[float] = None


@dataclass
class SteerRun:
    """单次 run 的插话缓冲与状态（进程态；与 ``_running_tasks`` 同生命周期）。"""

    task_id: int
    run_id: str = ""
    session_id: str = ""
    items: list[SteerItem] = field(default_factory=list)
    by_client_id: dict[str, SteerItem] = field(default_factory=dict)
    seq_counter: int = 0
    count: int = 0
    critical_depth: int = 0
    replan_hint: bool = False
    ended: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


#: 运行中任务的插话缓冲：``task_id -> SteerRun``（本进程）。
_runs: dict[int, SteerRun] = {}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _redis(deps: SteerDeps) -> Any:
    if deps.get_redis is not None:
        return deps.get_redis()
    from app.core.state import get_redis

    return get_redis()


async def _emit_semantic(
    event_type: str,
    *,
    task_id: int,
    run_id: str = "",
    semantic_key: str,
    payload: dict[str, Any],
    correlation_id: Optional[str] = None,
) -> None:
    """best-effort 语义事件（WB-3d）：失败只记日志，不影响插话受理/注入/降级。"""
    if not int(task_id or 0):
        return
    try:
        from app.services import semantic_events  # noqa: WPS433 - 惰性导入便于测试替换

        await semantic_events.emit(
            event_type=event_type,
            task_id=int(task_id),
            run_id=run_id or "",
            semantic_key=semantic_key,
            payload=payload,
            correlation_id=correlation_id,
        )
    except Exception as exc:  # noqa: BLE001 - 事件失败不得拖垮插话主链路
        logger.warning(
            "steer 语义事件上报失败（不影响插话）：type=%s task_id=%s error=%s",
            event_type,
            task_id,
            type(exc).__name__,
        )


def _default_is_running(task_id: int) -> bool:
    """默认运行态探测：``orchestrator._running_tasks``（真源 Java task_runs，见 D51）。"""
    from app.core import orchestrator

    return int(task_id) in orchestrator._running_tasks


def _running(deps: SteerDeps, task_id: int) -> bool:
    probe = deps.is_running or _default_is_running
    try:
        return bool(probe(int(task_id)))
    except Exception as exc:  # noqa: BLE001 - 探测失败按未运行处理，宁可拒绝不误注入
        logger.warning("steer 运行态探测失败（按未运行处理）：task_id=%s err=%s", task_id, type(exc).__name__)
        return False


async def _default_emit(
    state: Mapping[str, Any],
    *,
    role: str,
    content: str,
    metadata: Optional[dict[str, Any]],
) -> None:
    from app.core.orchestrator import _emit_conversation_message

    await _emit_conversation_message(state, role=role, content=content, metadata=metadata)


async def _emit(
    state: Mapping[str, Any],
    *,
    content: str,
    metadata: dict[str, Any],
    deps: SteerDeps,
) -> None:
    """下发 APPLIED 消息（既有 conversation_message；不新增 WS 事件）。"""
    if deps.emit_message is not None:
        await deps.emit_message(state, role="user", content=content, metadata=metadata)
        return
    await _default_emit(state, role="user", content=content, metadata=metadata)


async def _set_result(key: str, payload: Mapping[str, Any], deps: SteerDeps) -> None:
    try:
        await _redis(deps).set(
            key, json.dumps(dict(payload), ensure_ascii=False), ex=STEER_TTL_SECONDS
        )
    except Exception as exc:  # noqa: BLE001 - 结果落盘失败只影响后续幂等回放，不阻断本次受理
        logger.warning("steer 幂等结果写入失败：key=%s err=%s", key, type(exc).__name__)


async def _read_result(key: str, deps: SteerDeps) -> Optional[dict[str, Any]]:
    try:
        raw = await _redis(deps).get(key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("steer 幂等结果读取失败：key=%s err=%s", key, type(exc).__name__)
        return None
    if not raw:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    if raw == _PENDING_MARKER:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


async def _claim_once(key: str, deps: SteerDeps) -> bool:
    """Redis SETNX + TTL（D58）。Redis 不可用 fail-open（进程内 ``by_client_id`` 仍去重）。"""
    try:
        claimed = await _redis(deps).set(key, _PENDING_MARKER, nx=True, ex=STEER_TTL_SECONDS)
        return bool(claimed)
    except Exception as exc:  # noqa: BLE001 - Redis 故障不得阻断插话主链路
        logger.warning("steer 幂等键写入失败（Redis 不可用，进程内去重兜底）：key=%s err=%s", key, type(exc).__name__)
        return True


async def _count_incr(task_id: int, deps: SteerDeps) -> Optional[int]:
    """``steer:count:{task_id}`` INCR；Redis 不可用返回 ``None``（调用方用进程内计数）。"""
    try:
        return int(await _redis(deps).incr(STEER_COUNT_KEY.format(task_id=task_id)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("steer 计数 INCR 失败（按进程内计数）：task_id=%s err=%s", task_id, type(exc).__name__)
        return None


async def _count_decr(task_id: int, deps: SteerDeps) -> None:
    try:
        await _redis(deps).decr(STEER_COUNT_KEY.format(task_id=task_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("steer 计数回退失败：task_id=%s err=%s", task_id, type(exc).__name__)


async def _count_clear(task_id: int, deps: SteerDeps) -> None:
    """run 结束 DEL 计数（D58）。"""
    try:
        await _redis(deps).delete(STEER_COUNT_KEY.format(task_id=task_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("steer 计数清理失败：task_id=%s err=%s", task_id, type(exc).__name__)


# ---------------------------------------------------------------------------
# run 生命周期
# ---------------------------------------------------------------------------


def get_run(task_id: int) -> Optional[SteerRun]:
    """取本进程的 run 缓冲；不存在/已结束返回 ``None``。"""
    run = _runs.get(int(task_id))
    if run is None or run.ended:
        return None
    return run


async def ensure_run(task_id: int, *, run_id: str = "", session_id: str = "", deps: Optional[SteerDeps] = None) -> SteerRun:
    """登记/重置一次 run 的插话缓冲（G3 在 ``_run_task_graph`` 注册 ctx 后调用）。

    同一 ``run_id`` 重复调用幂等保留；**不同 run_id**（重试产生新 run）视为新一轮：
    记录旧 run 未注入项并丢弃、DEL 旧计数，再建空缓冲。
    """
    deps = deps or SteerDeps()
    task_id = int(task_id)
    existing = _runs.get(task_id)
    if existing is not None and not existing.ended and (
        not run_id or not existing.run_id or existing.run_id == str(run_id)
    ):
        if session_id:
            existing.session_id = str(session_id)
        if run_id and not existing.run_id:
            existing.run_id = str(run_id)
        return existing
    if existing is not None:
        # 新 run：旧缓冲不跨 run 自动重发（SE-7F：run 结束前端降级 queued 自行 flush）。
        leftover = [item.queue_id for item in existing.items if item.status != STATUS_INJECTED]
        existing.ended = True
        # WB-3d：被新 run 替换而失效的未注入项 → steer_dropped（不自动重发）。
        for item in existing.items:
            if item.status in (STATUS_QUEUED, STATUS_STEERING):
                await _emit_semantic(
                    "steer_dropped",
                    task_id=task_id,
                    run_id=existing.run_id,
                    semantic_key=f"steer:{task_id}:{item.queue_id}:dropped",
                    payload={"queue_id": item.queue_id, "reason_code": "run_replaced"},
                    correlation_id=item.queue_id,
                )
        if leftover:
            logger.info(
                "steer：新 run 替换旧缓冲，未注入项交给前端降级（不自动重发）：task_id=%s leftover=%s",
                task_id,
                leftover,
            )
    await _count_clear(task_id, deps)
    run = SteerRun(task_id=task_id, run_id=str(run_id or ""), session_id=str(session_id or ""))
    _runs[task_id] = run
    return run


def reset_all() -> None:
    """清空全部进程态缓冲（测试隔离 / 进程收尾用）。"""
    for run in _runs.values():
        run.ended = True
    _runs.clear()


# ---------------------------------------------------------------------------
# 临界区（工具调用执行中 / 不可中断段）
# ---------------------------------------------------------------------------


def begin_critical(task_id: int) -> None:
    """进入临界区（可嵌套）：此期间受理的插话一律 pending，不发 APPLIED。"""
    run = get_run(task_id)
    if run is not None:
        run.critical_depth += 1


def end_critical(task_id: int) -> None:
    """离开临界区（与 :func:`begin_critical` 配对；防御性钳到 0）。"""
    run = get_run(task_id)
    if run is not None:
        run.critical_depth = max(0, run.critical_depth - 1)


@asynccontextmanager
async def critical_section(task_id: int) -> AsyncIterator[None]:
    """``async with steer.critical_section(task_id):``（工具执行 / LLM 调用等不可中断段）。"""
    begin_critical(task_id)
    try:
        yield
    finally:
        end_critical(task_id)


def is_critical(task_id: int) -> bool:
    run = get_run(task_id)
    return bool(run is not None and run.critical_depth > 0)


# ---------------------------------------------------------------------------
# 受理（HTTP 入口调用）
# ---------------------------------------------------------------------------


def _validate(task_id: int, client_message_id: str, queue_id: str, payload: Any) -> tuple[str, str, dict[str, Any]]:
    if not int(task_id):
        raise ApiError(ErrorCode.PARAM_INVALID, "task_id 不能为空", http_status=400)
    cmid = str(client_message_id or "").strip()
    qid = str(queue_id or "").strip()
    if not cmid:
        raise ApiError(ErrorCode.PARAM_INVALID, "client_message_id 不能为空", http_status=400)
    if not qid:
        raise ApiError(ErrorCode.PARAM_INVALID, "queue_id 不能为空", http_status=400)
    if not isinstance(payload, Mapping):
        raise ApiError(ErrorCode.PARAM_INVALID, "payload 必须是对象", http_status=400)
    text = str(payload.get("text") or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "payload.text 不能为空", http_status=400)
    return cmid, qid, {**dict(payload), "text": text}


async def submit_steer(
    *,
    task_id: int,
    client_message_id: str,
    queue_id: str,
    version: int,
    payload: Mapping[str, Any],
    session_id: str = "",
    deps: Optional[SteerDeps] = None,
) -> dict[str, Any]:
    """受理一次插话（``POST /api/v1/tasks/{task_id}/steer`` 的 Python 侧实现）。

    幂等（D58 / V-3）：``steer:{task_id}:{client_message_id}`` SETNX + TTL 7d；
    同 id 第 2/3 次返回首次结果、**不重复入缓冲**、不重复计数。

    上限（V-7）：``steer:count:{task_id}`` INCR，第 6 次 ``accepted=false`` +
    ``reason="建议新建任务"``（计数回退保持 5）。

    临界区（V-4）：``inCriticalSection`` 时受理成功但 ``pending=true``（不发 APPLIED），
    离开临界区到达步骤边界才注入并下发 APPLIED。

    Returns:
        ``{ok, accepted, pending?, reason?, at_step?}``（wire snake_case，与契约一致）。
    """
    deps = deps or SteerDeps()
    task_id = int(task_id)
    cmid, qid, clean_payload = _validate(task_id, client_message_id, queue_id, payload)
    try:
        version_no = int(version)
    except (TypeError, ValueError) as exc:
        raise ApiError(ErrorCode.PARAM_INVALID, "version 必须是整数", http_status=400) from exc

    run = get_run(task_id)
    if run is None:
        if not _running(deps, task_id):
            logger.info("steer 拒绝：任务未在运行中（task_id=%s queueId=%s）", task_id, qid)
            await _emit_semantic(
                "steer_rejected",
                task_id=task_id,
                semantic_key=f"steer:{task_id}:{cmid}:rejected:run_not_active",
                payload={"client_message_id": cmid, "reason_code": "run_not_active"},
                correlation_id=qid,
            )
            return {"ok": True, "accepted": False, "reason": "任务未在运行中，无法插话"}
        # G3 未显式 ensure_run 时惰性建缓冲（与 _running_tasks 协同；仍受运行态探测约束）。
        run = await ensure_run(task_id, session_id=session_id, deps=deps)
    if session_id and run.session_id and str(session_id) != run.session_id:
        logger.warning(
            "steer 的 session_id 与 run 不符（以 run 为准）：task_id=%s req=%s run=%s",
            task_id,
            session_id,
            run.session_id,
        )

    idem_key = STEER_IDEM_KEY.format(task_id=task_id, client_message_id=cmid)
    async with run.lock:
        # ① 进程内幂等（Redis 不可用时仍保证同 id ×N 只入缓冲一次）
        local = run.by_client_id.get(cmid)
        if local is not None:
            return _result_for_duplicate(local, run)

        # ② Redis SETNX（跨请求/跨进程；同 id 返回首次结果）
        if not await _claim_once(idem_key, deps):
            first = await _read_result(idem_key, deps)
            if first is not None:
                orphan = _recover_orphan(run, cmid, qid, version_no, clean_payload, session_id)
                if orphan is not None:
                    await _set_result(idem_key, orphan, deps)
                    await _emit_semantic(
                        "steer_submitted",
                        task_id=task_id,
                        run_id=run.run_id,
                        semantic_key=f"steer:{task_id}:{cmid}:submitted",
                        payload={"client_message_id": cmid, "queue_id": qid, "accepted": True},
                        correlation_id=qid,
                    )
                    logger.info("steer 幂等键命中但当前 run 缓冲缺失，已按首次受理结果补入队：task_id=%s", task_id)
                    return orphan
                logger.info("steer 幂等命中（返回首次结果）：task_id=%s queueId=%s", task_id, qid)
                return first
            logger.info("steer 幂等键已占位但结果未落盘（首次仍在处理中）：task_id=%s", task_id)
            return {"ok": True, "accepted": True, "pending": run.critical_depth > 0, "duplicate": True}

        # ③ 上限计数（accept 5 次；第 6 次拒绝并回退计数）
        counted = await _count_incr(task_id, deps)
        if counted is None:
            run.count += 1
            counted = run.count
        if counted > MAX_STEER_PER_RUN:
            if counted is not None:
                await _count_decr(task_id, deps)
            if run.count > MAX_STEER_PER_RUN:
                run.count = MAX_STEER_PER_RUN
            result = {
                "ok": True,
                "accepted": False,
                "reason": REJECT_REASON_NEW_TASK,
            }
            await _set_result(idem_key, result, deps)
            await _emit_semantic(
                "steer_rejected",
                task_id=task_id,
                run_id=run.run_id,
                semantic_key=f"steer:{task_id}:{cmid}:rejected:max_steer_per_run",
                payload={"client_message_id": cmid, "reason_code": "max_steer_per_run"},
                correlation_id=qid,
            )
            logger.info("steer 拒绝：超过 maxSteerPerRun=%s（task_id=%s）", MAX_STEER_PER_RUN, task_id)
            return result
        run.count = max(run.count, counted)

        # ④ 入缓冲（到达序 seq；临界区只影响 pending 文案，不改变入队）
        run.seq_counter += 1
        item = SteerItem(
            task_id=task_id,
            client_message_id=cmid,
            queue_id=qid,
            version=version_no,
            text=clean_payload["text"],
            payload=clean_payload,
            session_id=str(session_id or run.session_id or ""),
            seq=run.seq_counter,
            status=STATUS_QUEUED,
            received_at=float(deps.now()),
        )
        run.items.append(item)
        run.by_client_id[cmid] = item
        pending = run.critical_depth > 0
        result = {"ok": True, "accepted": True, "pending": pending}
        await _set_result(idem_key, result, deps)
        await _emit_semantic(
            "steer_submitted",
            task_id=task_id,
            run_id=run.run_id,
            semantic_key=f"steer:{task_id}:{cmid}:submitted",
            payload={"client_message_id": cmid, "queue_id": qid, "accepted": True},
            correlation_id=qid,
        )
        logger.info(
            "steer 已受理：task_id=%s queueId=%s seq=%s count=%s pending=%s",
            task_id,
            qid,
            item.seq,
            run.count,
            pending,
        )
        return result


def _result_for_duplicate(item: SteerItem, run: SteerRun) -> dict[str, Any]:
    """同 clientMessageId 的进程内回放：已注入回 at_step，未注入回 pending 态。"""
    if item.status == STATUS_INJECTED:
        return {"ok": True, "accepted": True, "pending": False, "at_step": item.at_step}
    if item.status == STATUS_DROPPED:
        return {"ok": True, "accepted": False, "reason": "插话已随 run 结束失效"}
    return {"ok": True, "accepted": True, "pending": run.critical_depth > 0, "duplicate": True}


def _recover_orphan(
    run: SteerRun,
    client_message_id: str,
    queue_id: str,
    version: int,
    payload: Mapping[str, Any],
    session_id: str,
) -> Optional[dict[str, Any]]:
    """孤儿兜底：Redis 幂等键已受理但当前 run 缓冲里没有该项（进程重启/旧 run 丢失）。

    仅在当前 run 未满 5 次时补入队（不重复计数）；已注入过的（结果带 ``at_step``）
    不会走到这里（调用方先返回首次结果）。多进程并发 steer 不在支持范围（D51）。
    """
    if run.ended or run.count >= MAX_STEER_PER_RUN:
        return None
    existing = run.by_client_id.get(client_message_id) or next(
        (entry for entry in run.items if entry.client_message_id == client_message_id), None
    )
    if existing is not None:
        # 局部索引丢失但项还在缓冲：恢复映射，按重复处理（不重复入队）
        run.by_client_id[existing.client_message_id] = existing
        return _result_for_duplicate(existing, run)
    run.seq_counter += 1
    item = SteerItem(
        task_id=run.task_id,
        client_message_id=str(client_message_id),
        queue_id=str(queue_id),
        version=int(version),
        text=str(payload.get("text") or ""),
        payload=dict(payload),
        session_id=str(session_id or run.session_id or ""),
        seq=run.seq_counter,
        status=STATUS_QUEUED,
    )
    run.items.append(item)
    run.by_client_id[item.client_message_id] = item
    return {"ok": True, "accepted": True, "pending": run.critical_depth > 0, "duplicate": True, "recovered": True}


# ---------------------------------------------------------------------------
# 原子 drain（步骤边界取件；queued → steering，CAS/锁防重复注入）
# ---------------------------------------------------------------------------


async def drain(
    task_id: int,
    *,
    queue_ids: Optional[Sequence[str]] = None,
    limit: Optional[int] = None,
    deps: Optional[SteerDeps] = None,
) -> list[SteerItem]:
    """原子取待注入项：``queued → steering``（同一项绝不被两次 drain 取到）。

    Args:
        task_id: 任务 ID。
        queue_ids: 指定取哪些队列项（乱序取；不传 = 按到达序全取）。
        limit: 本次最多取几项。
        deps: 注入点（测试用假件）。

    Returns:
        本次**独占**取得的项（按 seq 排序；调用方负责注入上下文并发 APPLIED）。
    """
    del deps  # 预留：drain 本身只操作进程态，不触 Redis
    run = get_run(task_id)
    if run is None:
        return []
    async with run.lock:
        if run.ended:
            return []
        wanted = {str(qid) for qid in queue_ids} if queue_ids is not None else None
        selected: list[SteerItem] = []
        for item in sorted(run.items, key=lambda entry: entry.seq):
            if item.status != STATUS_QUEUED:
                continue
            if wanted is not None and item.queue_id not in wanted:
                continue
            item.status = STATUS_STEERING
            selected.append(item)
            if limit is not None and len(selected) >= int(limit):
                break
        return selected


# ---------------------------------------------------------------------------
# 步骤边界注入 + APPLIED 发射
# ---------------------------------------------------------------------------


def context_message(item: SteerItem) -> str:
    """注入 LLM 上下文的 user 指令文本（原样 payload.text；不追加额外 LLM 判定）。"""
    return item.text


def applied_metadata(item: SteerItem) -> dict[str, Any]:
    """APPLIED metadata（events.md §5.3 冻结三键，camelCase；不得增删）。"""
    return {"steered": True, "queueId": item.queue_id, "atStep": int(item.at_step or 0)}


async def inject_at_boundary(
    state: Optional[Mapping[str, Any]] = None,
    *,
    task_id: Optional[int] = None,
    step_order: int = 0,
    queue_ids: Optional[Sequence[str]] = None,
    deps: Optional[SteerDeps] = None,
) -> list[SteerItem]:
    """**步骤边界**注入（G3 在 ReAct turn 之间调用；禁 mid-token）。

    流程：drain（queued→steering）→ 逐项发 APPLIED（既有 ``conversation_message``，
    role=user，metadata ``{steered,queueId,atStep}``）→ 标记 injected + 记实际注入步
    ``at_step`` / ``injectedAt`` → 置 ``run.replanHint=True``。

    Args:
        queue_ids: 指定本次注入哪些项（乱序取；不传 = 按到达序全取）。

    Returns:
        本次已注入的项；调用方按到达序把 :func:`context_message` 拼入下一轮上下文。
    """
    deps = deps or SteerDeps()
    tid = int(task_id if task_id is not None else (state or {}).get("task_id") or 0)
    if not tid:
        return []
    items = await drain(tid, queue_ids=queue_ids, deps=deps)
    if not items:
        return []
    at_step = max(1, int(step_order or 0))
    run = get_run(tid)
    emitted_state: Mapping[str, Any] = dict(state or {}, task_id=tid)
    for item in items:
        item.at_step = at_step
        item.injected_at = float(deps.now())
        item.status = STATUS_INJECTED
        metadata = applied_metadata(item)
        try:
            await _emit(emitted_state, content=item.text, metadata=metadata, deps=deps)
        except Exception as exc:  # noqa: BLE001 - 发射失败不得回滚已注入上下文（避免重复注入）
            logger.warning(
                "steer APPLIED 发射失败（项已标记 injected，前端靠 run 结束降级）：task_id=%s queueId=%s err=%s",
                tid,
                item.queue_id,
                type(exc).__name__,
            )
        await _set_result(
            STEER_IDEM_KEY.format(task_id=tid, client_message_id=item.client_message_id),
            {"ok": True, "accepted": True, "pending": False, "at_step": at_step},
            deps,
        )
        await _emit_semantic(
            "steer_applied",
            task_id=tid,
            run_id=run.run_id if run is not None else "",
            semantic_key=f"steer:{tid}:{item.queue_id}:applied:{at_step}",
            payload={
                "queue_id": item.queue_id,
                "client_message_id": item.client_message_id,
                "at_step": at_step,
            },
            correlation_id=item.queue_id,
        )
        logger.info(
            "steer 已在步骤边界注入：task_id=%s queueId=%s atStep=%s",
            tid,
            item.queue_id,
            at_step,
        )
    if run is not None:
        run.replan_hint = True
    return items


# ---------------------------------------------------------------------------
# replanHint（后续步骤可读；是否触发重规划不强制）
# ---------------------------------------------------------------------------


def replan_hint(task_id: int) -> bool:
    """本 run 是否已收到插话（提示后续步骤可重规划）。"""
    run = get_run(task_id)
    return bool(run is not None and run.replan_hint)


def has_injected(task_id: int) -> bool:
    """本 run 是否有插话真正注入上下文（LA-1：判定 user_correction 信号）。"""
    run = get_run(task_id)
    if run is None:
        return False
    return any(item.status == STATUS_INJECTED for item in run.items)


def consume_replan_hint(task_id: int) -> bool:
    """读取并清除 replanHint（消费一次；未置位返回 ``False``）。"""
    run = get_run(task_id)
    if run is None or not run.replan_hint:
        return False
    run.replan_hint = False
    return True


# ---------------------------------------------------------------------------
# run 结束：清计数 + 降级信号（前端 steering→queued；后端不自动重发）
# ---------------------------------------------------------------------------


def buffered(task_id: int, *, statuses: Sequence[str] = (STATUS_QUEUED, STATUS_STEERING)) -> list[SteerItem]:
    """当前缓冲中指定状态的项（诊断/单测；不改状态）。"""
    run = _runs.get(int(task_id))
    if run is None:
        return []
    wanted = {str(status) for status in statuses}
    return [item for item in sorted(run.items, key=lambda entry: entry.seq) if item.status in wanted]


async def end_run(
    task_id: int,
    *,
    emit_run_end: Optional[Callable[[int], Awaitable[None]]] = None,
    deps: Optional[SteerDeps] = None,
) -> dict[str, Any]:
    """run 结束（done/error/cancelled 同）：清计数、返回需前端降级的 queueId。

    「run 结束信号」沿用**既有** ``agent_status done`` / ``tasks.status``（不新增 WS 事件）。
    若调用方已有信号路径，``emit_run_end`` 传 ``None`` 即可（默认不重复发）；
    单测/需要显式补发时传入回调。**后端不自动重发**未注入项（``auto_resend=false``）。

    Returns:
        ``{degraded, signal_required, signal, auto_resend, count, replan_hint}``。
    """
    deps = deps or SteerDeps()
    task_id = int(task_id)
    run = _runs.pop(task_id, None)
    if run is None:
        return {
            "degraded": [],
            "signal_required": False,
            "signal": "existing_agent_status_done",
            "auto_resend": False,
            "count": 0,
            "replan_hint": False,
        }
    run.ended = True
    degraded: list[str] = []
    for item in run.items:
        if item.status in (STATUS_QUEUED, STATUS_STEERING):
            item.status = STATUS_DROPPED
            degraded.append(item.queue_id)
            # WB-3d：run 结束仍未注入 → steer_dropped（不自动重发）。
            await _emit_semantic(
                "steer_dropped",
                task_id=task_id,
                run_id=run.run_id,
                semantic_key=f"steer:{task_id}:{item.queue_id}:dropped",
                payload={"queue_id": item.queue_id, "reason_code": "run_ended"},
                correlation_id=item.queue_id,
            )
    count = int(run.count)
    hint = bool(run.replan_hint)
    await _count_clear(task_id, deps)
    if degraded and emit_run_end is not None:
        try:
            await emit_run_end(task_id)
        except Exception as exc:  # noqa: BLE001 - 结束信号失败不改变「已结束」事实
            logger.warning("steer run 结束信号发射失败：task_id=%s err=%s", task_id, type(exc).__name__)
    logger.info(
        "steer run 结束：task_id=%s count=%s degraded_queueIds=%s auto_resend=false",
        task_id,
        count,
        degraded,
    )
    return {
        "degraded": degraded,
        "signal_required": bool(degraded),
        "signal": "existing_agent_status_done",
        "auto_resend": False,
        "count": count,
        "replan_hint": hint,
    }