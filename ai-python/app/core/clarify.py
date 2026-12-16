"""本文件用途
------------
clarify 挂起节点 + resume 解析 + 三层记忆回写编排（SE-6B 动作 2 / 动作 4）。

是什么
------
``metadata.clarify`` 是 evaluator 驱动的**新挂起类型**（与 plan 确认 / tool_permission 并列）：
评估器判定「信息不足且必须问人」时，节点下发澄清卡（``conversation_message`` + ``metadata.clarify``）
并 ``interrupt()`` 挂起；用户经 ``POST /tasks/{id}/clarify`` 回填槽位 / 其他补充 / 跳过，
经 ``Command(resume=...)`` 在**同一 thread_id** 续跑（D56）。

依据契约
--------
- ``contracts/ws/events.md`` §5.3 SE 扩展字段（SE-0 冻结）：``metadata.clarify`` 键集
  ``{cardId, round, slots, questions(≤3), resumeToken, allowOther(恒 true), defaultIfSkipped,
  status("awaiting_input"|"resolved"|"superseded"|"expired"), assumptionNote?}``。
  **本模块不新增/不改写任何键**，也不新增 WS 事件（走既有 ``conversation_message``）。
- ``contracts/openapi/java-api.yaml`` / ``python-internal.yaml`` ``/tasks/{task_id}/clarify``：
  request ``{resume_token, session_id, slot_patch?, other_text?, skip?}`` →
  response ``{ok, card_version, new_intents?}``。
- ``doc/架构决策记录.md`` **D58**（§16.8）：``clarify:resume:{resume_token}`` SETNX + TTL 7d，
  同 token 返回首次结果、不重复续跑；挂起态复用 ``orchestrator:ctx:{task_id}`` 的语义
  （本模块写自己的兄弟键 ``clarify:ctx:{task_id}``，见 hook 规格，避免与 orchestrator 抢同一 key）。
- ``doc/电子规划/se/cards/SE-6B-CLARIFY-BE.md`` 动作 2 / 动作 4 / V-5~V-10。

记忆边界铁律（``app/core/memory.py`` §5/§6，**逐条遵守**）
----------------------------------------------------------
- **log 层**（Q&A 完整原文 → ``conversation_logs``）：Python 只经 ``_emit_conversation_message``
  下发 ``conversation_message``，**业务表由 Java 写**；服务端留痕走 system_logs（logger）。
- **info 层**（本次澄清确定的事实 → ``agent_memories``）：Python **直写**
  （``memory.write_agent_memory``，category/confidence 取 memory.py 冻结枚举）。
- **knowledge 层**（跨会话稳定知识 → ``global_memories``）：**仅 Java 可写**，Python 经
  ``POST /api/v1/callback/memories`` 回调（``java_callback.get_java_callback_client().report_memory``）。

本模块**没有任何** ``global_memories`` 直写路径，也**不写业务表**。

不重造挂起机制
--------------
- 挂起：``langgraph.types.interrupt``（与 ``await_confirmation_node`` 同一机制）；
- 续跑：``Command(resume=...)`` + ``orchestrator._task_thread_id`` 拼出的**同一** thread_id
  （复用 ``orchestrator._get_task_graph``，不新建图）；
- 跨重启：Redis 上下文（同 ``_remember_ctx_breadcrumb`` 语义，7 天 TTL）由本模块读写。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Optional

from app.core import clarify_evaluator
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

__all__ = [
    "CLARIFY_TTL_SECONDS",
    "ClarifyDeps",
    "MAX_CLARIFY_ROUNDS",
    "STATUS_AWAITING_INPUT",
    "STATUS_EXPIRED",
    "STATUS_RESOLVED",
    "STATUS_SUPERSEDED",
    "apply_three_layer_writeback",
    "build_clarify_card",
    "clarify_node",
    "parse_clarify_resume",
    "read_clarify_context",
    "remember_clarify_context",
    "resume_clarify",
]

# ---------------------------------------------------------------------------
# 常量（数值/键形全部来自 D58 与卡面，冻结）
# ---------------------------------------------------------------------------

#: 同任务最多澄清轮数；达上限→**强制降级交付**（列未确认项，不再问第 3 轮）。
MAX_CLARIFY_ROUNDS = 2

#: 澄清卡状态（events.md §5.3 冻结词表）。
STATUS_AWAITING_INPUT = "awaiting_input"
STATUS_RESOLVED = "resolved"
STATUS_SUPERSEDED = "superseded"
STATUS_EXPIRED = "expired"

#: 幂等键与上下文键（D58 §六：``clarify:resume:{resume_token}`` SETNX + TTL 7d）。
CLARIFY_RESUME_KEY = "clarify:resume:{resume_token}"
CLARIFY_CARD_EMIT_KEY = "clarify:card:{task_id}:{round}"
CLARIFY_CONTEXT_KEY = "clarify:ctx:{task_id}"

#: TTL 与 breadcrumb 对齐（7 天）。
CLARIFY_TTL_SECONDS = 7 * 24 * 3600

#: 409 状态冲突码：冻结码表 40901（``java-api.yaml`` ``/tasks/{id}/clarify`` 的 409 描述：
#: 「resume_token 已失效 / 卡已 superseded|expired，业务码 40901」）。数值冻结，不新增码值。
CODE_CONFLICT = 40901

#: 「首次处理中」占位（SETNX 先占位、算完再覆盖为首次结果）。
_PENDING_MARKER = "__clarify_pending__"


# ---------------------------------------------------------------------------
# 依赖注入（单测全程 mock：Redis / interrupt / WS / 记忆 / Java 回调 / 图续跑）
# ---------------------------------------------------------------------------


@dataclass
class ClarifyDeps:
    """clarify 的全部外部副作用入口；``None`` = 用真实实现（惰性导入）。

    单测传假实现即可完整覆盖挂起/续跑/幂等/回写，不需要 Redis / MySQL / Chroma / 真模型。
    """

    #: ``emit_message(state, *, role, content, metadata=None)`` → WS ``conversation_message``。
    emit_message: Optional[Callable[..., Awaitable[None]]] = None
    #: ``interrupt(payload)`` → 挂起点（真实实现是 ``langgraph.types.interrupt``）。
    interrupt: Optional[Callable[[dict[str, Any]], Any]] = None
    #: ``get_redis()`` → Redis 异步客户端（幂等键/上下文）。
    get_redis: Optional[Callable[[], Any]] = None
    #: ``memory_lookup(state, gap)`` → 记忆命中的既有事实（去重，避免重复追问）。
    memory_lookup: Optional[Callable[[Mapping[str, Any], Mapping[str, Any]], Awaitable[Optional[dict[str, Any]]]]] = None
    #: ``write_agent_memory(record)`` → **info 层**直写 ``agent_memories``。
    write_agent_memory: Optional[Callable[[Any], Awaitable[int]]] = None
    #: ``report_global_memory(payload)`` → **knowledge 层**经 Java 回调写 ``global_memories``。
    report_global_memory: Optional[Callable[[dict[str, Any]], Awaitable[Any]]] = None
    #: ``schedule_resume(context, decision)`` → 同步触发 ``Command(resume=...)``（不阻塞 HTTP）。
    schedule_resume: Optional[Callable[[dict[str, Any], dict[str, Any]], Any]] = None
    #: ``notify_parked(state)`` → 置 waiting_input（会话输入不锁；composer 仍可用）。
    notify_parked: Optional[Callable[[Mapping[str, Any]], Awaitable[None]]] = None
    #: ``persist_message(payload)`` → clarify 卡/答案落库（Java ``/callback/clarify/messages``）。
    persist_message: Optional[Callable[[dict[str, Any]], Awaitable[Any]]] = None


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _conflict(message: str) -> ApiError:
    """409 状态冲突（HTTP 409 + 冻结码 40901）。"""
    return ApiError(CODE_CONFLICT, message, http_status=409)


def _state_task_id(state: Mapping[str, Any]) -> int:
    return int(state.get("task_id") or 0)


def _state_session_id(state: Mapping[str, Any]) -> str:
    return str(state.get("session_id") or "")


def _resume_token_for(task_id: int, round_no: int, session_id: str) -> str:
    """确定性 resumeToken（同一 task+round **恒等**）。

    为什么必须确定性：LangGraph 的 ``interrupt`` 在续跑时会**从节点开头重放**，
    若每次生成新 token，重放出的卡与用户手里的卡对不上（幂等键漂移）。
    """
    digest = hashlib.sha1(f"{task_id}|{round_no}|{session_id}".encode("utf-8")).hexdigest()[:16]
    return f"clr-{task_id}-r{round_no}-{digest}"


def _card_id_for(task_id: int, round_no: int) -> str:
    """确定性 cardId（前端按它做双仓去重，D58 双仓映射）。"""
    return f"clarify-{task_id}-{round_no}"


def _slot_specs(criteria: Optional[Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """把判据收敛成 ``normalizeOther`` 需要的槽位匹配表。"""
    specs: list[dict[str, Any]] = []
    for crit in criteria or ():
        if not isinstance(crit, Mapping):
            continue
        slot = str(crit.get("slot") or "").strip()
        if not slot:
            continue
        specs.append(
            {
                "slot": slot,
                "label": crit.get("label"),
                "keywords": list(crit.get("keywords") or ()),
                "options": list(crit.get("options") or ()),
            }
        )
    return specs


def _redis(deps: ClarifyDeps) -> Any:
    if deps.get_redis is not None:
        return deps.get_redis()
    from app.core.state import get_redis

    return get_redis()


async def _emit_semantic(
    event_type: str,
    *,
    state: Mapping[str, Any],
    semantic_key: str,
    payload: dict[str, Any],
    correlation_id: Optional[str] = None,
) -> None:
    """best-effort 语义事件（WB-3d）：失败只记日志，不影响澄清挂起/续跑。"""
    task_id = _state_task_id(state)
    if not task_id:
        return
    try:
        from app.services import semantic_events  # noqa: WPS433 - 惰性导入便于测试替换

        await semantic_events.emit(
            event_type=event_type,
            task_id=task_id,
            run_id=str(state.get("run_id") or ""),
            semantic_key=semantic_key,
            payload=payload,
            correlation_id=correlation_id,
        )
    except Exception as exc:  # noqa: BLE001 - 事件失败不得拖垮澄清主链路
        logger.warning(
            "clarify 语义事件上报失败（不影响挂起/续跑）：type=%s task_id=%s error=%s",
            event_type,
            task_id,
            type(exc).__name__,
        )


def _decision_kind(parsed: Mapping[str, Any]) -> str:
    """续跑决策种类（枚举，不含正文）。"""
    if parsed.get("skip"):
        return "skip"
    if parsed.get("other_text"):
        return "other"
    if parsed.get("slot_patch"):
        return "answer"
    return "empty"


def _resume_digests(parsed: Mapping[str, Any]) -> tuple[str, str]:
    """resume token 哈希 + 决策哈希（只存哈希，不存可重放 token/正文）。"""
    token = str(parsed.get("resume_token") or "")
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    material = json.dumps(
        {
            "skip": bool(parsed.get("skip")),
            "slot_patch": parsed.get("slot_patch") or {},
            "other_text": parsed.get("other_text") or "",
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    decision_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    return token_hash, decision_hash


async def _claim_once(key: str, deps: ClarifyDeps) -> bool:
    """Redis SETNX + TTL（D58 幂等键）。Redis 不可用时 fail-open（不阻断澄清，只告警）。"""
    try:
        client = _redis(deps)
        claimed = await client.set(key, _PENDING_MARKER, nx=True, ex=CLARIFY_TTL_SECONDS)
        return bool(claimed)
    except Exception as exc:  # noqa: BLE001 - Redis 故障不得阻断澄清主链路
        logger.warning("clarify 幂等键写入失败（Redis 不可用，按首次处理）：key=%s err=%s", key, type(exc).__name__)
        return True


async def _store_json(key: str, payload: Mapping[str, Any], deps: ClarifyDeps) -> None:
    try:
        await _redis(deps).set(key, json.dumps(payload, ensure_ascii=False), ex=CLARIFY_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clarify 结果写入失败：key=%s err=%s", key, type(exc).__name__)


async def _read_json(key: str, deps: ClarifyDeps) -> Optional[dict[str, Any]]:
    try:
        raw = await _redis(deps).get(key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("clarify 读取失败：key=%s err=%s", key, type(exc).__name__)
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


# ---------------------------------------------------------------------------
# metadata.clarify 构造（键集冻结，SE-0 动作 1）
# ---------------------------------------------------------------------------


def build_clarify_card(
    *,
    state: Optional[Mapping[str, Any]] = None,
    task_id: Optional[int] = None,
    round_no: int,
    questions: Sequence[Mapping[str, Any]],
    status: str = STATUS_AWAITING_INPUT,
    assumption_note: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict[str, Any]:
    """构造 ``metadata.clarify``（**只允许冻结键**，不新增字段）。

    Args:
        state: 图状态（取 ``task_id`` / ``session_id``）；离线调用可直接给 ``task_id``/``session_id``。
        round_no: 第几轮（从 1 开始）。
        questions: ``clarify_evaluator.buildQuestions`` 的输出（≤3）。
        status: 冻结词表之一。
        assumption_note: 跳过/降级时的假设说明（可选）。
    """
    tid = int(task_id if task_id is not None else _state_task_id(state or {}))
    sid = session_id if session_id is not None else _state_session_id(state or {})
    question_list = [dict(item) for item in questions]
    slots = [str(item.get("slot")) for item in question_list if item.get("slot")]
    defaults = {
        str(item["slot"]): item["defaultIfSkipped"]
        for item in question_list
        if item.get("slot") and item.get("defaultIfSkipped") not in (None, "")
    }
    card: dict[str, Any] = {
        "cardId": _card_id_for(tid, round_no),
        "round": round_no,
        "slots": slots,
        "questions": question_list,
        "resumeToken": _resume_token_for(tid, round_no, sid),
        "allowOther": True,
        "defaultIfSkipped": defaults,
        "status": status,
    }
    if assumption_note:
        card["assumptionNote"] = assumption_note
    return card


def _card_content(card: Mapping[str, Any], *, kind: str = "ask") -> str:
    """澄清卡的对话正文（人读；结构化数据在 ``metadata.clarify``）。"""
    if kind == "degrade":
        note = card.get("assumptionNote") or ""
        return f"澄清已达轮数上限，按已知信息继续执行。{note}".strip()
    questions = list(card.get("questions") or ())
    lines = [f"执行前需要确认 {len(questions)} 项信息（第 {card.get('round')} 轮）："]
    for index, question in enumerate(questions, 1):
        line = f"{index}. {question.get('question')}"
        default = question.get("defaultIfSkipped")
        if default not in (None, ""):
            line += f"（跳过则用：{default}）"
        lines.append(line)
    lines.append("可直接点选项、补充其他内容，或跳过（跳过按默认/假设继续）。")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# clarify 卡/答案落库（WB-3b D7 / WB-3d 接线）
# ---------------------------------------------------------------------------


def _clarify_request_id(task_id: int, card_id: str, kind: str, digest: str = "") -> str:
    """确定性幂等键（uuid5，CHAR(36)）：重放/重复提交由 Java callback_dedup 吸收。"""
    material = f"clarify:{task_id}:{card_id}:{kind}"
    if digest:
        material += f":{digest}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, material))


def _answer_content(parsed: Mapping[str, Any], card: Mapping[str, Any]) -> str:
    """答案正文（人读，落 ``conversation_logs``；不含 resume token 原文）。"""
    asked = {
        str(item.get("slot")): str(item.get("question") or "")
        for item in card.get("questions") or ()
        if isinstance(item, Mapping)
    }
    lines = ["澄清回答："]
    for slot, value in (parsed.get("slot_patch") or {}).items():
        lines.append(f"- 问：{asked.get(str(slot)) or slot}")
        lines.append(f"  答：{value}")
    other = str(parsed.get("other_text") or "").strip()
    if other:
        lines.append(f"- 其他补充：{other}")
    if parsed.get("skip"):
        lines.append("- 用户选择跳过（按默认/假设继续）")
    if len(lines) == 1:
        lines.append("- （未提供补充，按默认/假设继续）")
    return "\n".join(lines)


async def _persist(payload: dict[str, Any], deps: ClarifyDeps) -> None:
    """best-effort 落库：失败只记日志，不影响挂起/续跑。"""
    try:
        if deps.persist_message is not None:
            await deps.persist_message(payload)
            return
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_clarify_message(payload)
    except Exception as exc:  # noqa: BLE001 - 落库失败不得拖垮澄清主链路
        logger.warning(
            "clarify 落库失败（kind=%s task_id=%s card_id=%s）：%s",
            payload.get("kind"),
            payload.get("task_id"),
            payload.get("card_id"),
            type(exc).__name__,
        )


async def _persist_card(
    state: Mapping[str, Any],
    card: Mapping[str, Any],
    deps: ClarifyDeps,
) -> None:
    """落澄清卡：metadata 携带完整卡（含 resumeToken），刷新后提问板可恢复。"""
    task_id = _state_task_id(state)
    card_id = str(card.get("cardId") or "")
    if not task_id or not card_id:
        return
    await _persist(
        {
            "task_id": task_id,
            "request_id": _clarify_request_id(task_id, card_id, "card"),
            "kind": "card",
            "card_id": card_id,
            "round": int(card.get("round") or 0),
            "content": _card_content(card),
            "metadata": dict(card),
        },
        deps,
    )


async def _persist_answer(
    state: Mapping[str, Any],
    card: Mapping[str, Any],
    parsed: Mapping[str, Any],
    token_hash: str,
    decision_hash: str,
    assumptions: Sequence[str],
    deps: ClarifyDeps,
) -> None:
    """落答案：只存 token 哈希与决策枚举，不存可重放 token 原文。"""
    task_id = _state_task_id(state)
    card_id = str(card.get("cardId") or "")
    if not task_id or not card_id:
        return
    await _persist(
        {
            "task_id": task_id,
            "request_id": _clarify_request_id(
                task_id, card_id, "answer", f"{token_hash}:{decision_hash}"
            ),
            "kind": "answer",
            "card_id": card_id,
            "round": int(card.get("round") or 0),
            "content": _answer_content(parsed, card),
            "decision_kind": _decision_kind(parsed),
            "resume_token_hash": token_hash,
            "slot_keys": sorted(str(slot) for slot in (parsed.get("slot_patch") or {})),
            "assumption_note": "；".join(str(item) for item in assumptions) or None,
        },
        deps,
    )


# ---------------------------------------------------------------------------
# resume 解析（interrupt 续跑值 → 结构化决策）
# ---------------------------------------------------------------------------


def parse_clarify_resume(
    decision: Any,
    card: Optional[Mapping[str, Any]] = None,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """解析 ``Command(resume=...)`` 的续跑值。

    兼容形态：``dict``（契约形态）、``bool``（等价于 skip）、``None``（等价于 skip）。
    ``strict=True`` 时 token 不一致抛 409（HTTP 入口用）；节点内用 ``strict=False``（记 WARN 后继续，
    避免用户已提交的补丁因卡片版本竞态被整条丢弃）。
    """
    payload: Mapping[str, Any] = decision if isinstance(decision, Mapping) else {}
    if isinstance(decision, bool):
        payload = {"skip": decision}
    token = str(
        payload.get("resumeToken")
        or payload.get("resume_token")
        or ""
    ).strip()
    raw_patch = payload.get("slotPatch") or payload.get("slot_patch") or {}
    patch: dict[str, Any] = {}
    if isinstance(raw_patch, Mapping):
        for slot, value in raw_patch.items():
            key = str(slot).strip()
            if not key:
                continue
            if isinstance(value, str):
                value = value.strip()
            if value in (None, ""):
                continue
            patch[key] = value
    other_text = payload.get("otherText") or payload.get("other_text") or ""
    other_text = str(other_text).strip()
    skip = bool(payload.get("skip"))

    expected = str((card or {}).get("resumeToken") or "")
    matched = bool(expected) and token == expected
    if strict and expected and not matched:
        raise _conflict("resume_token 与挂起澄清卡不一致（卡片可能已被新轮次取代）")
    if expected and token and not matched:
        logger.warning(
            "clarify 续跑 token 不一致（继续应用补丁）：expected=%s got=%s", expected, token
        )
    return {
        "resume_token": token,
        "matched_token": matched,
        "slot_patch": patch,
        "other_text": other_text,
        "skip": skip,
    }


# ---------------------------------------------------------------------------
# Redis 上下文（挂起上下文 / 版本计数，跨重启恢复）
# ---------------------------------------------------------------------------


async def remember_clarify_context(
    *,
    task_id: int,
    user_id: int,
    agent_id: int,
    session_id: str,
    card: Mapping[str, Any],
    criteria: Optional[Sequence[Mapping[str, Any]]] = None,
    version: int = 0,
    run_id: str = "",
    status: str = STATUS_AWAITING_INPUT,
    deps: Optional[ClarifyDeps] = None,
) -> dict[str, Any]:
    """写挂起上下文（``clarify:ctx:{task_id}``，TTL 7d）—— 进程重启后仍能校验 token 与续跑。

    版本号 **只增不减**：卡版本由 ``resume_clarify`` 每次受理 +1（D58 「本地单调计数」），
    挂起节点重放/新一轮挂起时不得把已递增的版本写回旧值。
    """
    deps = deps or ClarifyDeps()
    previous = await read_clarify_context(task_id, deps)
    version = max(int(version), int((previous or {}).get("version") or 0))
    context = {
        "task_id": int(task_id),
        "user_id": int(user_id),
        "agent_id": int(agent_id),
        "session_id": str(session_id or ""),
        "run_id": str(run_id or ""),
        "status": status,
        "version": int(version),
        "card": dict(card),
        "criteria": [dict(item) for item in (criteria or ()) if isinstance(item, Mapping)],
    }
    try:
        await _redis(deps).setex(
            CLARIFY_CONTEXT_KEY.format(task_id=task_id),
            CLARIFY_TTL_SECONDS,
            json.dumps(context, ensure_ascii=False),
        )
    except Exception as exc:  # noqa: BLE001 - 上下文写失败只影响重启恢复，不阻断当前进程
        logger.warning("clarify 上下文写入失败：task_id=%s err=%s", task_id, type(exc).__name__)
    return context


async def read_clarify_context(task_id: int, deps: Optional[ClarifyDeps] = None) -> Optional[dict[str, Any]]:
    """读挂起上下文；无（过期/从未挂起）返回 ``None``。"""
    deps = deps or ClarifyDeps()
    return await _read_json(CLARIFY_CONTEXT_KEY.format(task_id=task_id), deps)


async def _patch_context_status(task_id: int, *, status: str, deps: ClarifyDeps) -> None:
    context = await read_clarify_context(task_id, deps)
    if not context:
        return
    context["status"] = status
    card = dict(context.get("card") or {})
    if card:
        card["status"] = status
        context["card"] = card
    try:
        await _redis(deps).setex(
            CLARIFY_CONTEXT_KEY.format(task_id=task_id),
            CLARIFY_TTL_SECONDS,
            json.dumps(context, ensure_ascii=False),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("clarify 上下文状态更新失败：task_id=%s err=%s", task_id, type(exc).__name__)


# ---------------------------------------------------------------------------
# 记忆去重（ASK_USER 前）：查 agent_memories / global_memories 的既有事实
# ---------------------------------------------------------------------------


def _value_from_memory_text(text: str) -> Optional[str]:
    """从记忆正文里抽取值（``label：值``/``label=值`` 取右侧；否则整句当值）。"""
    content = (text or "").strip()
    if not content:
        return None
    for sep in (":", "：", "="):
        if sep in content:
            right = content.split(sep, 1)[1].strip(" \t。；;,")
            return right or None
    return content[:200]


async def _default_memory_lookup(
    state: Mapping[str, Any],
    gap: Mapping[str, Any],
) -> Optional[dict[str, Any]]:
    """默认记忆去重：先在**私有**（agent_memories 向量）里找，再在**共享**（global）里找。

    fail-soft：Chroma/DB 不可用只 WARN（去重是优化，不是正确性前提）。
    命中判据（纯规则）：记忆正文包含槽位关键词，且能抽到非空值。
    """
    from app.core import memory

    slot = str(gap.get("slot") or "")
    keywords = [slot] + [str(item) for item in (gap.get("keywords") or ())] + [str(gap.get("label") or "")]
    keywords = [word for word in keywords if word]
    query = " ".join(dict.fromkeys(keywords + [str(gap.get("why_needed") or "")])).strip()
    if not query:
        return None
    user_id = int(state.get("user_id") or 0)
    agent_id = int(state.get("agent_id") or 0)

    async def _search_private() -> list[dict[str, Any]]:
        if not user_id or not agent_id:
            return []
        return await memory.search_agent_memories(user_id, agent_id, query, top_k=3)

    async def _search_shared() -> list[dict[str, Any]]:
        if not user_id:
            return []
        return await memory.search_global_memories(user_id, query, top_k=3)

    for layer, searcher in (("agent_memories", _search_private), ("global_memories", _search_shared)):
        try:
            hits = await searcher()
        except Exception as exc:  # noqa: BLE001 - 去重失败不影响澄清
            logger.warning("clarify 记忆去重检索失败（%s）：%s", layer, type(exc).__name__)
            continue
        for hit in hits or ():
            content = str(hit.get("content") or "")
            if not content:
                continue
            if not any(word.lower() in content.lower() for word in keywords if word):
                continue
            value = _value_from_memory_text(content)
            if not value:
                continue
            return {
                "value": value,
                "layer": layer,
                "memory_id": hit.get("source_id") or (hit.get("memory") or {}).get("id"),
                "confidence": hit.get("confidence"),
            }
    return None


async def _lookup_memory(
    state: Mapping[str, Any],
    gap: Mapping[str, Any],
    deps: ClarifyDeps,
) -> Optional[dict[str, Any]]:
    if deps.memory_lookup is not None:
        try:
            return await deps.memory_lookup(state, gap)
        except Exception as exc:  # noqa: BLE001
            logger.warning("clarify 记忆去重（注入实现）失败：%s", type(exc).__name__)
            return None
    return await _default_memory_lookup(state, gap)


async def _evaluate_with_memory(
    state: Mapping[str, Any],
    draft: Mapping[str, Any],
    criteria: Sequence[Mapping[str, Any]],
    base_context: Mapping[str, Any],
    deps: ClarifyDeps,
) -> dict[str, Any]:
    """两遍评估：先纯规则评估找「待问」槽位，再查记忆去重，命中即改走 SAFE_DEFAULT。"""
    pre = clarify_evaluator.evaluate(draft, criteria, base_context)
    if not pre["needClarify"]:
        return pre
    ask_slots = [
        route["slot"]
        for route in pre["routes"]
        if route.get("route") == clarify_evaluator.ROUTE_ASK_USER
    ]
    if not ask_slots:
        return pre
    gaps = {gap["slot"]: gap for gap in clarify_evaluator.toGaps(pre["defects"], criteria)}
    memory_hits = dict(base_context.get("memory") or {})
    for slot in ask_slots:
        if slot in memory_hits:
            continue
        hit = await _lookup_memory(state, gaps.get(slot) or {"slot": slot}, deps)
        if hit:
            memory_hits[slot] = hit
    if not memory_hits:
        return pre
    return clarify_evaluator.evaluate(draft, criteria, {**base_context, "memory": memory_hits})


# ---------------------------------------------------------------------------
# 下发（WS）/ 挂起前状态置位
# ---------------------------------------------------------------------------


async def _emit(
    state: Mapping[str, Any],
    *,
    role: str,
    content: str,
    metadata: Optional[dict[str, Any]],
    deps: ClarifyDeps,
) -> None:
    """下发 ``conversation_message``（不新增 WS 事件；Java 负责落 conversation_logs）。"""
    if deps.emit_message is not None:
        await deps.emit_message(state, role=role, content=content, metadata=metadata)
        return
    from app.core.orchestrator import _emit_conversation_message

    await _emit_conversation_message(state, role=role, content=content, metadata=metadata)


async def _emit_card_once(
    state: Mapping[str, Any],
    card: Mapping[str, Any],
    deps: ClarifyDeps,
) -> bool:
    """同一 (task, round) 的卡**只发一次**（interrupt 续跑会重放节点开头，副作用需幂等）。"""
    # 落库先于去重占位：即使后续中断/重放，Java 侧按确定性 request_id 去重，不会重复落行。
    await _persist_card(state, card, deps)
    key = CLARIFY_CARD_EMIT_KEY.format(task_id=_state_task_id(state), round=card.get("round"))
    if not await _claim_once(key, deps):
        logger.info(
            "clarify 澄清卡重复发射已抑制（interrupt 重放）：task_id=%s round=%s",
            _state_task_id(state),
            card.get("round"),
        )
        return False
    await _emit(
        state,
        role="assistant",
        content=_card_content(card),
        metadata={"clarify": dict(card)},
        deps=deps,
    )
    return True


async def _default_notify_parked(state: Mapping[str, Any]) -> None:
    """挂起期间置 ``waiting_input``（**会话输入不锁**：composer 仍可发，waiting_input 语义复用）。

    与 ``_run_task_graph`` 里 plan 挂起的处置一致：Agent 状态（Redis+WS）+ tasks.status 回调 Java。
    """
    user_id = int(state.get("user_id") or 0)
    agent_id = int(state.get("agent_id") or 0)
    task_id = _state_task_id(state)
    agent_config = state.get("agent_config")
    agent_name = str(getattr(agent_config, "name", "") or "agent")
    try:
        from app.core.state import set_agent_status

        await set_agent_status(
            user_id=user_id,
            agent_id=agent_id,
            agent_name=agent_name,
            status="waiting_input",
            task_id=task_id,
            message="等待你补充澄清信息",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("clarify 挂起置 Agent 状态失败：task_id=%s err=%s", task_id, type(exc).__name__)
    try:
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            task_id=task_id,
            status="waiting_input",
            run_id=str(state.get("run_id") or ""),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("clarify 挂起上报 Java 状态失败：task_id=%s err=%s", task_id, type(exc).__name__)


async def _notify(
    state: Mapping[str, Any],
    *,
    parked: bool,
    deps: ClarifyDeps,
) -> None:
    if not parked:
        return
    if deps.notify_parked is not None:
        await deps.notify_parked(state)
        return
    await _default_notify_parked(state)


def _interrupt(payload: dict[str, Any], deps: ClarifyDeps) -> Any:
    """真正的挂起点（复用 LangGraph ``interrupt``；由 checkpointer 按 thread_id 持久化）。"""
    if deps.interrupt is not None:
        return deps.interrupt(payload)
    from langgraph.types import interrupt

    return interrupt(payload)


# ---------------------------------------------------------------------------
# 三层记忆回写（log / info / knowledge）
# ---------------------------------------------------------------------------


def _compose_qa_text(
    facts: Sequence[Mapping[str, Any]],
    *,
    questions: Sequence[Mapping[str, Any]] = (),
    assumptions: Sequence[str] = (),
) -> str:
    """log 层正文：**完整原文**（问题 + 回答 + 假设），由 Java 落 ``conversation_logs``。"""
    asked = {str(item.get("slot")): str(item.get("question") or "") for item in questions}
    lines = ["澄清记录（完整原文）："]
    for fact in facts:
        slot = str(fact.get("slot"))
        question = asked.get(slot) or slot
        source = fact.get("source") or "user"
        lines.append(f"- 问：{question}")
        lines.append(f"  答：{fact.get('value')}（来源：{source}）")
    for note in assumptions:
        lines.append(f"- 假设：{note}")
    return "\n".join(lines)


def _global_category(criterion: Mapping[str, Any]) -> str:
    """knowledge 层的 ``global_memories.category``（枚举由 memory.py 冻结，不合法则回落 preference）。"""
    from app.core.memory import GLOBAL_MEMORY_CATEGORIES

    category = str(criterion.get("global_category") or "preference")
    return category if category in GLOBAL_MEMORY_CATEGORIES else "preference"


async def _default_write_agent_memory(record: Any) -> int:
    from app.core.memory import write_agent_memory

    return await write_agent_memory(record)


async def _default_report_global_memory(payload: dict[str, Any]) -> Any:
    from app.services.java_callback import get_java_callback_client

    return await get_java_callback_client().report_memory(payload)


async def apply_three_layer_writeback(
    state: Mapping[str, Any],
    facts: Sequence[Mapping[str, Any]],
    *,
    criteria: Optional[Sequence[Mapping[str, Any]]] = None,
    questions: Sequence[Mapping[str, Any]] = (),
    assumptions: Sequence[str] = (),
    card: Optional[Mapping[str, Any]] = None,
    deps: Optional[ClarifyDeps] = None,
) -> dict[str, Any]:
    """三层回写编排（严格遵守 memory.py §5 边界）。

    - **log 层**：完整原文经 ``conversation_message`` 下发 → **Java** 落 ``conversation_logs``；
    - **info 层**：本次事实 → ``memory.write_agent_memory`` 直写 ``agent_memories``（Python 权限内）；
    - **knowledge 层**：稳定知识 → ``/api/v1/callback/memories`` **Java 回调**写 ``global_memories``
      （Python **绝不**直写该表）。

    任一层失败只记日志（fail-soft），不影响任务继续。
    """
    deps = deps or ClarifyDeps()
    crit_index = {str(item.get("slot")): item for item in (criteria or ()) if isinstance(item, Mapping)}
    result: dict[str, Any] = {"log": {"emitted": False, "chars": 0}, "info": [], "knowledge": []}
    if not facts and not assumptions:
        return result

    # ---- log 层（完整原文；Java 写业务表）----
    text = _compose_qa_text(facts, questions=questions, assumptions=assumptions)
    log_metadata: dict[str, Any] = {}
    if card is not None:
        resolved = {key: value for key, value in card.items()}
        resolved["status"] = STATUS_RESOLVED
        if assumptions:
            resolved["assumptionNote"] = "；".join(str(note) for note in assumptions)
        log_metadata = {"clarify": resolved}
    try:
        await _emit(state, role="assistant", content=text, metadata=log_metadata or None, deps=deps)
        result["log"] = {"emitted": True, "chars": len(text)}
        logger.info(
            "clarify log 层已下发（交 Java 落 conversation_logs）：task_id=%s 完整原文 %s 字",
            _state_task_id(state),
            len(text),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("clarify log 层下发失败：task_id=%s err=%s", _state_task_id(state), type(exc).__name__)

    user_id = int(state.get("user_id") or 0)
    agent_id = int(state.get("agent_id") or 0)
    from app.core.memory import AgentMemoryRecord

    for fact in facts:
        slot = str(fact.get("slot") or "")
        if not slot:
            continue
        criterion = crit_index.get(slot) or {}
        label = str(criterion.get("label") or slot)
        value = fact.get("value")
        escalate = clarify_evaluator.shouldEscalateToKnowledge(fact, criterion)
        content = f"{label}：{value}"

        if escalate:
            # ---- knowledge 层：**只经 Java 回调**（Python 不直写 global_memories）----
            payload = {
                "user_id": user_id,
                "agent_id": agent_id,
                "category": _global_category(criterion),
                "content": content,
            }
            try:
                reporter = deps.report_global_memory or _default_report_global_memory
                response = await reporter(payload)
                memory_id = None
                if isinstance(response, Mapping):
                    memory_id = (response.get("data") if "data" in response else response.get("id"))
                result["knowledge"].append(
                    {
                        "slot": slot,
                        "memory_id": memory_id,
                        "via": "java_callback:/api/v1/callback/memories",
                    }
                )
                logger.info(
                    "clarify knowledge 层：经 Java 回调写 global_memories：task_id=%s slot=%s memory_id=%s",
                    _state_task_id(state),
                    slot,
                    memory_id,
                )
            except Exception as exc:  # noqa: BLE001 - 共享记忆失败不影响主链路
                logger.error("clarify knowledge 层回调失败（跳过本条）：slot=%s err=%s", slot, type(exc).__name__)
            continue

        # ---- info 层：本次事实 → Python 直写 agent_memories ----
        source = str(fact.get("source") or "user")
        record = AgentMemoryRecord(
            user_id=user_id,
            agent_id=agent_id,
            category=str(criterion.get("memory_category") or "task_preference"),
            content=content,
            source="user_explicit" if source.startswith("user") else "ai_auto",
            confidence="high" if source.startswith("user") else "medium",
            expiry_type="permanent" if source.startswith("user") else "temporary",
        )
        try:
            writer = deps.write_agent_memory or _default_write_agent_memory
            memory_id = await writer(record)
            result["info"].append({"slot": slot, "memory_id": memory_id, "layer": "agent_memories"})
            logger.info("clarify info 层：直写 agent_memories：task_id=%s slot=%s id=%s", _state_task_id(state), slot, memory_id)
        except Exception as exc:  # noqa: BLE001 - 私有记忆失败不影响主链路
            logger.error("clarify info 层写入失败（跳过本条）：slot=%s err=%s", slot, type(exc).__name__)
    return result


# ---------------------------------------------------------------------------
# 动作 2：clarify 挂起节点
# ---------------------------------------------------------------------------


def _merge_slots(
    draft: Mapping[str, Any],
    answers: Mapping[str, Any],
) -> dict[str, Any]:
    merged = dict(draft)
    merged.update(answers)
    return merged


async def clarify_node(
    state: Mapping[str, Any],
    *,
    criteria: Optional[Sequence[Mapping[str, Any]]] = None,
    draft: Optional[Mapping[str, Any]] = None,
    context: Optional[Mapping[str, Any]] = None,
    deps: Optional[ClarifyDeps] = None,
) -> dict[str, Any]:
    """clarify 挂起节点（``clarify_node(state) -> dict``，主控 G3 接线）。

    流程：评估 → （needClarify）下发卡 + 置 waiting_input + ``interrupt`` 挂起 →
    续跑后解析补丁/其他补充/跳过 → 重新评估（≤2 轮）→ 三层回写 → 返回状态增量。

    返回键（需在 ``TaskGraphState`` 声明，否则 LangGraph 会丢弃，见 hook 规格）：
    ``clarify_need`` / ``clarify_round`` / ``clarify_answers`` / ``clarify_new_intents`` /
    ``clarify_assumptions`` / ``clarify_degraded`` / ``clarify_questions`` / ``clarify_routes``。

    非阻塞：挂起期间置 ``waiting_input``（composer 不锁），用户既能答澄清卡，也能继续发会话消息。
    """
    deps = deps or ClarifyDeps()
    criterion_list = list(
        criteria if criteria is not None else (state.get("clarify_criteria") or ())
    )
    round_no = int(state.get("clarify_round") or 0)
    if not criterion_list:
        # 无判据 = 无澄清需求（不出卡，直通执行）
        return {
            "clarify_need": False,
            "clarify_round": round_no,
            "clarify_routes": [],
            "clarify_questions": [],
        }

    draft_map = dict(draft if draft is not None else (state.get("clarify_draft") or {}))
    base_context = dict(context if context is not None else (state.get("clarify_context") or {}))
    answers = dict(state.get("clarify_answers") or {})
    new_intents = [str(item) for item in (state.get("clarify_new_intents") or ())]
    assumptions = [str(item) for item in (state.get("clarify_assumptions") or ())]
    facts: list[dict[str, Any]] = []
    asked_questions: list[dict[str, Any]] = []
    last_card: Optional[dict[str, Any]] = None
    degraded = False

    evaluation = await _evaluate_with_memory(state, draft_map, criterion_list, base_context, deps)
    _log_memory_hits(evaluation)

    while evaluation["needClarify"] and not degraded:
        if round_no >= MAX_CLARIFY_ROUNDS:
            degraded = True
            unanswered = [
                route["slot"]
                for route in evaluation["routes"]
                if route.get("route") == clarify_evaluator.ROUTE_ASK_USER
            ]
            note = (
                f"已达澄清轮数上限（{MAX_CLARIFY_ROUNDS} 轮），按已知信息降级交付；"
                f"未确认项：{'、'.join(unanswered)}"
            )
            assumptions.append(note)
            if last_card is not None:
                last_card = {**last_card, "status": STATUS_RESOLVED, "assumptionNote": note}
            await _emit(
                state,
                role="assistant",
                content=note,
                metadata={"clarify": last_card} if last_card else None,
                deps=deps,
            )
            degraded_card_id = str(
                (last_card or {}).get("cardId") or _card_id_for(_state_task_id(state), round_no)
            )
            # WB-3d：强制降级交付（轮数上限）事件。
            await _emit_semantic(
                "clarify_degraded",
                state=state,
                semantic_key=f"clarify:{_state_task_id(state)}:{degraded_card_id}:degraded",
                payload={
                    "card_id": degraded_card_id,
                    "round": round_no,
                    "reason_code": "max_rounds",
                },
                correlation_id=degraded_card_id,
            )
            logger.info("clarify 降级交付：task_id=%s 未确认=%s", _state_task_id(state), unanswered)
            break

        round_no += 1
        card = build_clarify_card(
            state=state,
            round_no=round_no,
            questions=evaluation["questions"],
            status=STATUS_AWAITING_INPUT,
        )
        last_card = card
        asked_questions.extend(card["questions"])
        emitted = await _emit_card_once(state, card, deps)
        # WB-3d：clarify_requested（卡已创建；message_id 为引用位，见下方说明）。
        # D7 的 Python 落库端点未在本卡接线（SE-0 前端去重门禁未关闭），因此不伪造
        # conversation_logs message_id；card_id 已可完整定位卡片，接线后用真实 id 替换。
        await _emit_semantic(
            "clarify_requested",
            state=state,
            semantic_key=f"clarify:{_state_task_id(state)}:{card['cardId']}:requested",
            payload={
                "card_id": str(card["cardId"]),
                "round": int(card["round"]),
                "message_id": "",
                "question_count": len(card["questions"]),
                "slot_keys": [str(slot) for slot in card.get("slots") or ()],
            },
            correlation_id=str(card["cardId"]),
        )
        # 续跑时 LangGraph 会从节点开头重放：卡已发过（emitted=False）说明这是重放，
        # 不得再次写 awaiting 上下文，也不得再把任务状态改回 waiting_input（会覆盖
        # 续跑方刚置回的 executing，导致任务终态回调无法落库、前端永远停在等待输入）。
        if emitted:
            await remember_clarify_context(
                task_id=_state_task_id(state),
                user_id=int(state.get("user_id") or 0),
                agent_id=int(state.get("agent_id") or 0),
                session_id=_state_session_id(state),
                card=card,
                criteria=criterion_list,
                # 版本号由 resume_clarify 独占递增；这里传 0，写入时取 max(旧值) 保持单调
                version=0,
                run_id=str(state.get("run_id") or ""),
                deps=deps,
            )
            await _notify(state, parked=True, deps=deps)
        logger.info(
            "clarify 挂起等待用户补充：task_id=%s round=%s questions=%s",
            _state_task_id(state),
            round_no,
            [question["slot"] for question in card["questions"]],
        )
        decision = _interrupt(card, deps)
        parsed = parse_clarify_resume(decision, card, strict=False)
        # WB-3d：clarify_resumed（interrupt 续跑返回即恢复；只存哈希/枚举，不存 token/正文）。
        token_hash, decision_hash = _resume_digests(parsed)
        await _emit_semantic(
            "clarify_resumed",
            state=state,
            semantic_key=(
                f"clarify:{_state_task_id(state)}:{card['cardId']}:resumed:"
                f"{token_hash}:{decision_hash}"
            ),
            payload={
                "card_id": str(card["cardId"]),
                "decision_kind": _decision_kind(parsed),
                "message_id": "",
                "resume_token_hash": token_hash,
                "slot_keys": sorted(str(slot) for slot in (parsed.get("slot_patch") or {})),
            },
            correlation_id=str(card["cardId"]),
        )

        # ---- skip → 按 defaultIfSkipped 降级 + assumptionNote（V-7）----
        if parsed["skip"]:
            applied: list[str] = []
            missing: list[str] = []
            for question in card["questions"]:
                slot = str(question["slot"])
                if slot in answers:
                    continue
                default = question.get("defaultIfSkipped")
                if default in (None, ""):
                    missing.append(slot)
                    continue
                answers[slot] = default
                facts.append({"slot": slot, "value": default, "source": "default"})
                applied.append(f"{slot}={default}")
            note = "已跳过澄清"
            if applied:
                note += "，按默认值继续：" + "；".join(applied)
            if missing:
                note += "，未确认项：" + "、".join(missing) + "（按假设继续）"
            assumptions.append(note)
            logger.info("clarify 用户跳过：task_id=%s %s", _state_task_id(state), note)

        # ---- 槽位补丁 → 直接补槽续跑 ----
        for slot, value in parsed["slot_patch"].items():
            answers[slot] = value
            facts.append({"slot": slot, "value": value, "source": "user"})

        # ---- 其他补充 → 可映射补槽；不可映射 append 新轮（禁静默丢弃，V-8）----
        if parsed["other_text"]:
            normalized = clarify_evaluator.normalizeOther(
                parsed["other_text"], _slot_specs(criterion_list)
            )
            for slot, value in normalized["slot_patch"].items():
                answers[slot] = value
                facts.append({"slot": slot, "value": value, "source": "user"})
            intents = [item for item in normalized["new_intents"] if item]
            if intents:
                new_intents.extend(intents)
                notice = "已新增需求：" + "；".join(intents)
                await _emit(state, role="assistant", content=notice, metadata=None, deps=deps)
                logger.info("clarify 其他补充产生新意图（开新轮并已显式通知）：%s", intents)

        # 本轮回答落库（user 侧证据）：与 clarify_resumed 语义事件同源，失败不阻断续跑。
        await _persist_answer(
            state, card, parsed, token_hash, decision_hash, assumptions, deps
        )

        draft_map = _merge_slots(draft_map, answers)
        evaluation = await _evaluate_with_memory(state, draft_map, criterion_list, base_context, deps)
        _log_memory_hits(evaluation)

    if not evaluation["needClarify"] and last_card is not None and not degraded:
        # 澄清完成：卡状态推进到 resolved（写回上下文，后续同 token 请求幂等）
        last_card = {**last_card, "status": STATUS_RESOLVED}
        # 同步下发 resolved 卡：会话输入当「其他补充」的续跑路径也能让前端实时更新状态
        # （同一 cardId 的重复 resolved 在 clarify store 中幂等）。
        if facts:
            await _emit(
                state,
                role="assistant",
                content="澄清已确认，继续执行。",
                metadata={"clarify": last_card},
                deps=deps,
            )

    tiers = await apply_three_layer_writeback(
        state,
        facts,
        criteria=criterion_list,
        questions=asked_questions,
        assumptions=assumptions,
        card=last_card if (facts or degraded) else None,
        deps=deps,
    )
    if facts or degraded:
        await _patch_context_status(
            _state_task_id(state),
            status=STATUS_RESOLVED,
            deps=deps,
        )
    # 评估器自动解析的槽位（记忆命中 / 安全默认）同样属于已确认事实：并入 answers，
    # 供执行提示词显式注入，避免「记忆里已有答案但执行阶段依然不知道」。
    for route in evaluation.get("routes") or ():
        slot = str(route.get("slot") or "").strip()
        if not slot or slot in answers:
            continue
        if route.get("route") == clarify_evaluator.ROUTE_SAFE_DEFAULT:
            value = route.get("default_if_skipped")
            if value not in (None, ""):
                answers[slot] = value
    return {
        "clarify_need": False,
        "clarify_round": round_no,
        "clarify_answers": answers,
        "clarify_new_intents": new_intents,
        "clarify_assumptions": assumptions,
        "clarify_degraded": degraded,
        "clarify_questions": [dict(item) for item in asked_questions],
        "clarify_routes": evaluation["routes"],
        "clarify_memory": tiers,
    }


def _log_memory_hits(evaluation: Mapping[str, Any]) -> None:
    """把评估器给出的「记忆命中」文案落日志（命中日志证据；纯函数只产文本）。"""
    for route in evaluation.get("routes") or ():
        text = route.get("log") if isinstance(route, Mapping) else None
        if text:
            logger.info(str(text))


# ---------------------------------------------------------------------------
# 动作 2：resume 入口（HTTP 层调用；幂等 + 同 thread 续跑）
# ---------------------------------------------------------------------------


def _task_thread_id(context: Mapping[str, Any]) -> str:
    """拼续跑 ``thread_id``：**直接复用 orchestrator 的规则**（D56 / P4.5 §7.1）。

    主图 = ``session_id``；worker = ``{session_id}:{task_id}``（``context["worker"]`` 区分）。
    绝不自造规则：thread_id 不一致 → checkpointer 找不到挂起点 → 静默从 START 重跑。
    """
    from app.core import orchestrator

    return orchestrator._task_thread_id(
        session_id=context.get("session_id") or None,
        user_id=int(context.get("user_id") or 0),
        agent_id=int(context.get("agent_id") or 0),
        task_id=int(context.get("task_id") or 0),
        worker=bool(context.get("worker")),
    )


async def _resume_graph(context: Mapping[str, Any], decision: Mapping[str, Any]) -> Any:
    """``Command(resume=...)`` 续跑挂起图（同一 compiled graph 单例 + 同一 thread_id）。"""
    from langgraph.types import Command

    from app.core import orchestrator

    graph = orchestrator._get_task_graph()
    config = {"configurable": {"thread_id": _task_thread_id(context)}}
    return await graph.ainvoke(Command(resume=dict(decision)), config=config)


def _default_schedule_resume(context: Mapping[str, Any], decision: Mapping[str, Any]) -> None:
    """默认续跑调度：后台任务（HTTP 立即返回，卡片版本本地单调 +1）。"""

    async def _runner() -> None:
        try:
            result = await _resume_graph(context, decision)
            if isinstance(result, Mapping) and "__interrupt__" in result:
                logger.info("clarify 续跑后再次挂起（新一轮澄清）：task_id=%s", context.get("task_id"))
        except Exception:  # noqa: BLE001 - 后台续跑失败只记日志；任务由 watchdog/用户重试兜底
            logger.exception("clarify 续跑失败：task_id=%s", context.get("task_id"))

    asyncio.create_task(_runner())


async def resume_clarify(
    *,
    task_id: int,
    resume_token: str,
    session_id: Optional[str] = None,
    slot_patch: Optional[Mapping[str, Any]] = None,
    other_text: Optional[str] = None,
    skip: bool = False,
    deps: Optional[ClarifyDeps] = None,
) -> dict[str, Any]:
    """澄清卡续跑（``POST /api/v1/tasks/{task_id}/clarify`` 的 Python 侧实现）。

    幂等（D58 / V-5）：``clarify:resume:{resume_token}`` SETNX + TTL 7d；
    同 token 第 2/3 次调用**返回首次结果**、**不重复续跑**，卡片版本只 +1 一次。

    Args:
        task_id: 任务 ID。
        resume_token: 澄清卡 ``metadata.clarify.resumeToken`` 原样回传（幂等键）。
        session_id: 会话标识（与挂起时不一致只告警，以挂起时为准 —— 同 ``submit_user_input``）。
        slot_patch: 槽位补丁 ``{slot: value}``。
        other_text: 「其他补充」自由文本（归一化出 new_intents，禁静默丢弃）。
        skip: 跳过（按 ``defaultIfSkipped`` 降级并记 assumptionNote）。
        deps: 注入点（单测用假 Redis / 假续跑）。

    Returns:
        ``{"ok": True, "cardVersion": int, "newIntents": [...]?}``；幂等命中返回首次结果。
    """
    deps = deps or ClarifyDeps()
    token = str(resume_token or "").strip()
    if not token:
        raise ApiError(ErrorCode.PARAM_INVALID, "resume_token 不能为空", http_status=400)

    # ask_user 工具与 clarify 共用同一张卡/端点；先检查工具级追问，命中则不入图续跑。
    from app.core import ask_user as ask_user_core  # noqa: WPS433

    if await ask_user_core.has_pending(task_id):
        try:
            return await ask_user_core.resume_ask(
                task_id=task_id,
                resume_token=token,
                slot_patch=slot_patch,
                other_text=other_text,
                skip=skip,
            )
        except ask_user_core.AskUserError as exc:
            raise _conflict(str(exc)) from exc

    context = await read_clarify_context(task_id, deps)
    if not context:
        raise _conflict("澄清卡已失效或已过期（无挂起上下文，请重新发起任务）")
    card = dict(context.get("card") or {})
    if not card:
        raise _conflict("澄清卡上下文缺失（card 为空）")

    key = CLARIFY_RESUME_KEY.format(resume_token=token)
    claimed = await _claim_once(key, deps)
    if not claimed:
        first = await _read_json(key, deps)
        if first is not None:
            logger.info("clarify 幂等命中（同 resume_token 重复提交，返回首次结果）：task_id=%s", task_id)
            return first
        logger.info("clarify 幂等键已占位但结果未落盘（首次仍在处理中）：task_id=%s", task_id)
        return {
            "ok": True,
            "cardVersion": int(context.get("version") or 0),
            "duplicate": True,
            "status": card.get("status") or STATUS_AWAITING_INPUT,
        }

    if str(card.get("status") or "") != STATUS_AWAITING_INPUT:
        raise _conflict(f"澄清卡当前状态为 {card.get('status')}，不再接受续跑")
    if token != str(card.get("resumeToken") or ""):
        raise _conflict("resume_token 与挂起澄清卡不一致（卡片可能已被新轮次取代）")
    if session_id and context.get("session_id") and session_id != context["session_id"]:
        logger.warning(
            "澄清续跑的 session_id 与挂起时不符（以挂起时为准）：task_id=%s req=%s ctx=%s",
            task_id,
            session_id,
            context.get("session_id"),
        )

    decision: dict[str, Any] = {
        "resumeToken": token,
        "slotPatch": {str(k): v for k, v in (slot_patch or {}).items()},
        "otherText": str(other_text or "").strip(),
        "skip": bool(skip),
    }
    new_intents: list[str] = []
    if decision["otherText"]:
        normalized = clarify_evaluator.normalizeOther(
            decision["otherText"], _slot_specs(context.get("criteria") or ())
        )
        if normalized["slot_patch"]:
            decision["slotPatch"] = {**normalized["slot_patch"], **decision["slotPatch"]}
        new_intents = [item for item in normalized["new_intents"] if item]
        if new_intents:
            # 新轮由 Java 落库（业务表只有 Java 能写）；这里只回传 + 打点，禁静默丢弃。
            logger.info("clarify 其他补充产生新意图（回传 Java 开新轮）：task_id=%s intents=%s", task_id, new_intents)

    version = int(context.get("version") or 0) + 1
    result: dict[str, Any] = {"ok": True, "cardVersion": version}
    if new_intents:
        result["newIntents"] = new_intents

    resolved_card = {**card, "status": STATUS_RESOLVED}
    await _store_json(key, result, deps)
    await remember_clarify_context(
        task_id=task_id,
        user_id=int(context.get("user_id") or 0),
        agent_id=int(context.get("agent_id") or 0),
        session_id=str(context.get("session_id") or ""),
        card=resolved_card,
        criteria=context.get("criteria") or (),
        version=version,
        run_id=str(context.get("run_id") or ""),
        status=STATUS_RESOLVED,
        deps=deps,
    )
    scheduler = deps.schedule_resume or _default_schedule_resume
    scheduler(dict(context), decision)
    logger.info(
        "clarify 已受理续跑：task_id=%s version=%s skip=%s otherText=%s newIntents=%s",
        task_id,
        version,
        decision["skip"],
        bool(decision["otherText"]),
        len(new_intents),
    )
    return result