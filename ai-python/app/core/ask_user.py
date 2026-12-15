"""交互式追问核心：``ask_user`` 工具的挂起、卡片、作答与幂等。

复用现有 clarify 卡的 wire 形状（``conversation_message.metadata.clarify`` +
``POST /tasks/{id}/clarify``），但**不占用 LangGraph 的 clarify 节点**：
工具在 execute 节点内等待 Redis 中的作答，用户回执由 ``resume_clarify`` 首段转入本模块。
这样不会因为工具级 interrupt 导致 execute 节点重放、重复执行前面的工具。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Mapping, Optional
from types import SimpleNamespace

logger = logging.getLogger(__name__)

ASK_CONTEXT_KEY = "ask:ctx:{task_id}"
ASK_ANSWER_KEY = "ask:answer:{token}"
ASK_LOCK_KEY = "ask:lock:{task_id}"
ASK_LOCK_TTL_SECONDS = 5
ASK_TTL_SECONDS = 3600
ASK_POLL_SECONDS = 0.5
ASK_MAX_QUESTIONS = 3
STATUS_AWAITING = "awaiting_input"
STATUS_RESOLVED = "resolved"
STATUS_EXPIRED = "expired"


class AskUserError(RuntimeError):
    """追问无法建立或已超时。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _redis() -> Any:
    from app.core.state import get_redis

    return get_redis()


def _json(value: Mapping[str, Any]) -> str:
    return json.dumps(dict(value), ensure_ascii=False)


async def _read_json(value: Any) -> Optional[dict[str, Any]]:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def normalize_questions(raw: Any, fallback_question: str = "") -> list[dict[str, Any]]:
    """把模型输入收敛成 clarify 卡 questions（≤3，slot 稳定且唯一）。"""
    items: list[Any] = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, Mapping):
        items = [raw]
    if not items and fallback_question.strip():
        items = [{"question": fallback_question}]
    questions: list[dict[str, Any]] = []
    for index, item in enumerate(items[:ASK_MAX_QUESTIONS], 1):
        if isinstance(item, str):
            item = {"question": item}
        if not isinstance(item, Mapping):
            continue
        text = str(item.get("question") or item.get("label") or "").strip()
        if not text:
            continue
        slot = str(item.get("slot") or item.get("id") or f"q{index}").strip() or f"q{index}"
        options = item.get("options") if isinstance(item.get("options"), list) else []
        normalized_options = [
            str(option).strip()
            for option in options
            if str(option).strip()
        ][:8]
        default = item.get("defaultIfSkipped", item.get("default"))
        questions.append(
            {
                "slot": slot,
                "question": text[:500],
                "options": normalized_options,
                "defaultIfSkipped": default,
            }
        )
    if not questions:
        raise AskUserError("至少提供一个非空问题")
    return questions


def _card(task_id: int, questions: list[dict[str, Any]]) -> dict[str, Any]:
    token = f"ask-{task_id}-{uuid.uuid4().hex[:16]}"
    return {
        "cardId": f"ask-{task_id}-{uuid.uuid4().hex[:12]}",
        "round": 1,
        "slots": [item["slot"] for item in questions],
        "questions": questions,
        "resumeToken": token,
        "allowOther": True,
        "defaultIfSkipped": {
            item["slot"]: item["defaultIfSkipped"]
            for item in questions
            if item.get("defaultIfSkipped") not in (None, "")
        },
        "status": STATUS_AWAITING,
    }


def _state(context: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "task_id": int(context.get("task_id") or 0),
        "agent_id": int(context.get("agent_id") or 0),
        "user_id": int(context.get("user_id") or 0),
        "session_id": str(context.get("session_id") or ""),
        "run_id": str(context.get("run_id") or ""),
        "context_isolated": False,
        "agent_config": SimpleNamespace(name=str(context.get("agent_name") or "agent")),
    }


def _content(card: Mapping[str, Any], note: str = "") -> str:
    lines = []
    if note:
        lines.append(note)
    lines.append(f"执行前需要确认 {len(card.get('questions') or [])} 项信息：")
    for index, question in enumerate(card.get("questions") or [], 1):
        line = f"{index}. {question.get('question')}"
        options = question.get("options") or []
        if options:
            line += f"（可选：{' / '.join(options)}）"
        default = question.get("defaultIfSkipped")
        if default not in (None, ""):
            line += f"（跳过则用：{default}）"
        lines.append(line)
    lines.append("可直接点选项、补充其他内容，或跳过。")
    return "\n".join(lines)


async def _notify(state: Mapping[str, Any], *, parked: bool) -> None:
    from app.core.clarify import _default_notify_parked

    try:
        if parked:
            await _default_notify_parked(state)
            return
        from app.core.state import set_agent_status

        await set_agent_status(
            user_id=int(state.get("user_id") or 0),
            agent_id=int(state.get("agent_id") or 0),
            agent_name=str(getattr(state.get("agent_config"), "name", "") or "agent"),
            status="running",
            task_id=int(state.get("task_id") or 0),
            message="已收到补充，继续执行",
        )
        from app.services.java_callback import get_java_callback_client

        await get_java_callback_client().report_task_status(
            task_id=int(state.get("task_id") or 0),
            status="executing",
            run_id=str(state.get("run_id") or ""),
        )
    except Exception as exc:  # noqa: BLE001 - 状态通知失败不改变追问语义
        logger.warning("ask_user 状态通知失败：task_id=%s err=%s",
                       state.get("task_id"), type(exc).__name__)


async def create_ask(context: Mapping[str, Any], questions: list[dict[str, Any]]) -> dict[str, Any]:
    """建立追问上下文并发卡，返回卡片。"""
    task_id = int(context.get("task_id") or 0)
    if task_id <= 0:
        raise AskUserError("ask_user 仅在任务上下文中可用")
    card = _card(task_id, questions)
    record = {
        "task_id": task_id,
        "token": card["resumeToken"],
        "card": card,
        "status": STATUS_AWAITING,
        "session_id": str(context.get("session_id") or ""),
        "agent_id": int(context.get("agent_id") or 0),
        "user_id": int(context.get("user_id") or 0),
        "run_id": str(context.get("run_id") or ""),
        "created_at": _now(),
    }
    redis = _redis()
    await redis.set(
        ASK_CONTEXT_KEY.format(task_id=task_id),
        _json(record),
        ex=ASK_TTL_SECONDS,
    )
    state = _state(context)
    from app.core import orchestrator

    await orchestrator._emit_conversation_message(
        state,
        role="assistant",
        content=_content(card),
        metadata={"clarify": card},
    )
    await orchestrator._emit_semantic_event(
        "clarify_requested",
        task_id=task_id,
        run_id=str(context.get("run_id") or ""),
        semantic_key=f"clarify:{task_id}:{card['cardId']}:requested",
        payload={
            "card_id": str(card["cardId"]),
            "round": 1,
            "message_id": "",
            "question_count": len(card["questions"]),
            "slot_keys": [str(slot) for slot in card["slots"]],
        },
        correlation_id=str(card["cardId"]),
    )
    await _notify(state, parked=True)
    return record


async def read_context(task_id: int) -> Optional[dict[str, Any]]:
    try:
        return await _read_json(await _redis().get(ASK_CONTEXT_KEY.format(task_id=task_id)))
    except Exception as exc:  # noqa: BLE001 - Redis 不可用时按无挂起处理
        logger.warning("读取 ask_user 上下文失败：task_id=%s err=%s", task_id, type(exc).__name__)
        return None


async def has_pending(task_id: int) -> bool:
    context = await read_context(task_id)
    return bool(context and context.get("status") == STATUS_AWAITING)


async def pending_token(task_id: int) -> str:
    context = await read_context(task_id)
    if not context or context.get("status") != STATUS_AWAITING:
        return ""
    return str(context.get("token") or "")


async def _acquire_ask_lock(redis: Any, task_id: int, timeout: float = 5.0) -> str:
    """互斥锁：串行化「作答写入」与「超时过期」两个状态迁移，避免互相覆盖。"""
    key = ASK_LOCK_KEY.format(task_id=task_id)
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        if await redis.set(key, "1", ex=ASK_LOCK_TTL_SECONDS, nx=True):
            return key
        if asyncio.get_running_loop().time() >= deadline:
            raise AskUserError("追问状态正在变更，请稍后重试")
        await asyncio.sleep(0.05)


async def _release_ask_lock(redis: Any, key: str) -> None:
    try:
        await redis.delete(key)
    except Exception:  # noqa: BLE001
        pass


async def _complete_answer(
    answer: Mapping[str, Any],
    context: Mapping[str, Any],
    task_id: int,
) -> dict[str, Any]:
    state = _state(context)
    card = {**dict(context.get("card") or {}), "status": STATUS_RESOLVED}
    from app.core import orchestrator
    await orchestrator._emit_conversation_message(
        state,
        role="assistant",
        content="补充已收到，继续执行。",
        metadata={"clarify": card},
    )
    await orchestrator._emit_semantic_event(
        "clarify_resumed",
        task_id=task_id,
        run_id=str(context.get("run_id") or ""),
        semantic_key=f"clarify:{task_id}:{card.get('cardId')}:resumed:ask",
        payload={
            "card_id": str(card.get("cardId") or ""),
            "decision_kind": "ask_user",
            "message_id": "",
            "slot_keys": sorted(str(k) for k in (answer.get("slotPatch") or {})),
        },
        correlation_id=str(card.get("cardId") or ""),
    )
    await _notify(state, parked=False)
    return dict(answer)


async def wait_for_answer(
    context: Mapping[str, Any],
    *,
    timeout_seconds: float = 600.0,
) -> dict[str, Any]:
    """等待用户通过 clarify 端点/会话输入作答；超时抛 ``AskUserError``。"""
    task_id = int(context.get("task_id") or 0)
    token = str(context.get("token") or "")
    redis = _redis()
    context_key = ASK_CONTEXT_KEY.format(task_id=task_id)
    answer_key = ASK_ANSWER_KEY.format(token=token)
    deadline = asyncio.get_running_loop().time() + max(1.0, float(timeout_seconds))
    try:
        answer: Optional[dict[str, Any]] = None
        while asyncio.get_running_loop().time() < deadline:
            answer = await _read_json(await redis.get(answer_key))
            if answer is not None:
                return await _complete_answer(answer, context, task_id)
            await asyncio.sleep(ASK_POLL_SECONDS)

        # 超时边界与作答并发：加锁后重读，若用户恰好在边界完成作答则按成功处理；
        # 否则仅在仍为 awaiting_input 时置 expired，避免覆盖已 resolved 的状态。
        lock_key = await _acquire_ask_lock(redis, task_id)
        try:
            current = await _read_json(await redis.get(context_key)) or dict(context)
            answer = await _read_json(await redis.get(answer_key))
            if answer is None:
                if str(current.get("status") or "") == STATUS_AWAITING:
                    expired = {
                        **current,
                        "status": STATUS_EXPIRED,
                        "expired_at": _now(),
                    }
                    try:
                        await redis.set(
                            context_key,
                            _json(expired),
                            ex=ASK_TTL_SECONDS,
                        )
                    except Exception:  # noqa: BLE001
                        pass
                    context["status"] = STATUS_EXPIRED
                    context["expired_at"] = expired["expired_at"]
                elif str(current.get("status") or "") == STATUS_RESOLVED:
                    # 已作答但 answer key 已被消费/缺失：不能再判超时。
                    context["status"] = STATUS_RESOLVED
        finally:
            await _release_ask_lock(redis, lock_key)

        if answer is not None:
            return await _complete_answer(answer, context, task_id)
        raise AskUserError("等待用户补充超时，工具未继续执行")
    except asyncio.CancelledError:
        raise
    finally:
        try:
            await redis.delete(answer_key)
        except Exception:  # noqa: BLE001
            pass


async def resume_ask(
    *,
    task_id: int,
    resume_token: str,
    slot_patch: Optional[Mapping[str, Any]] = None,
    other_text: Optional[str] = None,
    skip: bool = False,
) -> dict[str, Any]:
    """写入作答并返回接口响应；同 token 幂等。"""
    context = await read_context(task_id)
    if not context:
        raise AskUserError("追问已失效或已过期（无挂起上下文）")
    if str(resume_token or "") != str(context.get("token") or ""):
        raise AskUserError("resume_token 与挂起追问不一致")
    if str(context.get("status") or "") != STATUS_AWAITING:
        if str(context.get("status") or "") == STATUS_RESOLVED:
            return {"ok": True, "cardVersion": 1, "duplicate": True, "status": STATUS_RESOLVED}
        raise AskUserError(f"追问当前状态为 {context.get('status')}，不再接受作答")

    redis = _redis()
    context_key = ASK_CONTEXT_KEY.format(task_id=task_id)
    answer_key = ASK_ANSWER_KEY.format(token=str(context.get("token") or ""))
    lock_key = await _acquire_ask_lock(redis, task_id)
    try:
        context = await read_context(task_id)
        if not context:
            raise AskUserError("追问已失效或已过期（无挂起上下文）")
        if str(resume_token or "") != str(context.get("token") or ""):
            raise AskUserError("resume_token 与挂起追问不一致")
        status = str(context.get("status") or "")
        if status != STATUS_AWAITING:
            if status == STATUS_RESOLVED:
                return {"ok": True, "cardVersion": 1, "duplicate": True, "status": STATUS_RESOLVED}
            raise AskUserError(f"追问当前状态为 {status}，不再接受作答")

        answer = {
            "slotPatch": {str(k): v for k, v in (slot_patch or {}).items()},
            "otherText": str(other_text or "").strip(),
            "skip": bool(skip),
            "answered_at": _now(),
        }
        claimed = await redis.set(answer_key, _json(answer), ex=ASK_TTL_SECONDS, nx=True)
        if not claimed:
            existing = await _read_json(await redis.get(answer_key))
            return {"ok": True, "cardVersion": 1, "duplicate": True, "answer": existing}

        context["status"] = STATUS_RESOLVED
        context["answered_at"] = answer["answered_at"]
        try:
            await redis.set(
                context_key,
                _json(context),
                ex=ASK_TTL_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("写回 ask_user 上下文失败：task_id=%s err=%s", task_id, type(exc).__name__)
        return {"ok": True, "cardVersion": 1, "status": STATUS_RESOLVED}
    finally:
        await _release_ask_lock(redis, lock_key)


async def resume_from_other(task_id: int, text: str) -> dict[str, Any]:
    token = await pending_token(task_id)
    if not token:
        raise AskUserError("当前没有待作答的追问")
    return await resume_ask(task_id=task_id, resume_token=token, other_text=text)


__all__ = [
    "ASK_CONTEXT_KEY",
    "AskUserError",
    "create_ask",
    "has_pending",
    "normalize_questions",
    "pending_token",
    "read_context",
    "resume_ask",
    "resume_from_other",
    "wait_for_answer",
]