"""可交互工具：``ask_user`` 与 ``todo``。

- ``ask_user``：信息不足时发结构化澄清卡并等待用户作答（复用 clarify wire 形状）；
- ``todo``：保存当前任务的长任务待办/计划状态（Redis，任务级持久，跨轮次可读）。
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.core import ask_user as ask_user_core
from app.jobs.context import get_tool_call_context
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

TODO_KEY = "todo:task:{task_id}"
TODO_TTL_SECONDS = 7 * 24 * 3600
_TODO_STATUSES = frozenset({"pending", "in_progress", "done", "blocked", "cancelled"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _task_context() -> tuple[Optional[int], Optional[int]]:
    context = get_tool_call_context()
    if context is None or context.task_id <= 0:
        return None, None
    return context.task_id, context.user_id


def _normalize_todo_items(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("items 必须是数组或合法 JSON") from exc
        raw = parsed
    if not isinstance(raw, list):
        raise ValueError("items 必须是数组")
    items: list[dict[str, Any]] = []
    for index, item in enumerate(raw, 1):
        if isinstance(item, str):
            item = {"content": item}
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or item.get("text") or "").strip()
        if not content:
            continue
        status = str(item.get("status") or "pending").strip().lower()
        if status not in _TODO_STATUSES:
            status = "pending"
        items.append(
            {
                "id": str(item.get("id") or f"t{index}"),
                "content": content[:500],
                "status": status,
            }
        )
    return items


def _todo_payload(items: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {status: 0 for status in _TODO_STATUSES}
    for item in items:
        counts[str(item.get("status") or "pending")] = counts.get(
            str(item.get("status") or "pending"), 0
        ) + 1
    return {
        "items": items,
        "counts": counts,
        "total": len(items),
    }


async def ask_user(
    questions: Any = None,
    question: str = "",
    context: str = "",
) -> ToolResult:
    """向用户发结构化澄清卡并等待作答。"""
    start = time.perf_counter()
    assert_tool_invokable("ask_user")
    tool_context = get_tool_call_context()
    if tool_context is None or tool_context.task_id <= 0:
        return ToolResult(
            tool="ask_user",
            ok=False,
            error_code="input_required",
            message="当前没有任务上下文；请直接在回复中向用户提问",
            data={"awaiting_user": True, "question": str(question or "")[:500]},
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    try:
        normalized = ask_user_core.normalize_questions(questions, str(question or ""))
    except ask_user_core.AskUserError as exc:
        return ToolResult(
            tool="ask_user",
            ok=False,
            message=str(exc),
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    request_context = {
        "task_id": tool_context.task_id,
        "user_id": tool_context.user_id,
        "agent_id": tool_context.agent_id,
        "agent_name": tool_context.agent_name,
        "session_id": tool_context.session_id,
        "run_id": tool_context.run_id,
    }
    try:
        record = await ask_user_core.create_ask(request_context, normalized)
        answer = await ask_user_core.wait_for_answer(record)
    except ask_user_core.AskUserError as exc:
        return ToolResult(
            tool="ask_user",
            ok=False,
            error_code="input_required",
            message=str(exc),
            data={"awaiting_user": False, "card_id": (record or {}).get("card", {}).get("cardId")}
            if "record" in locals()
            else None,
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )
    except Exception as exc:  # noqa: BLE001 - Redis/通知失败不得伪装成已提问
        return ToolResult(
            tool="ask_user",
            ok=False,
            error_code="ask_user_unavailable",
            message=f"追问通道不可用：{type(exc).__name__}",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    return ToolResult(
        tool="ask_user",
        ok=True,
        data={
            "card_id": str(record.get("card", {}).get("cardId") or ""),
            "questions": normalized,
            "answers": answer.get("slotPatch") or {},
            "other_text": answer.get("otherText") or "",
            "skip": bool(answer.get("skip")),
            "context": str(context or "")[:500],
        },
        message="用户已补充信息",
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


async def todo(
    action: str = "list",
    items: Any = None,
    id: str = "",
    status: str = "",
    content: str = "",
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """维护当前任务的待办/计划状态（Redis 持久，跨轮次可恢复）。"""
    start = time.perf_counter()
    assert_tool_invokable("todo")
    enforce_rate_limit(agent_id)

    task_id, _user_id = _task_context()
    if task_id is None:
        return ToolResult(
            tool="todo",
            ok=False,
            message="todo 仅在任务上下文中可用",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    from app.core.state import get_redis

    redis = get_redis()
    key = TODO_KEY.format(task_id=task_id)
    raw = await redis.get(key)
    state = json.loads(raw) if raw else {"items": []}
    current = state.get("items") if isinstance(state, dict) else []
    current = [item for item in current if isinstance(item, dict)]

    op = str(action or "list").strip().lower()
    if op == "list":
        payload = _todo_payload(current)
        return ToolResult(
            tool="todo",
            ok=True,
            data=payload,
            message=f"当前共 {payload['total']} 项待办",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    if op == "clear":
        await redis.delete(key)
        return ToolResult(
            tool="todo",
            ok=True,
            data=_todo_payload([]),
            message="待办已清空",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    if op in ("write", "replace"):
        try:
            current = _normalize_todo_items(items if items is not None else [])
        except ValueError as exc:
            return ToolResult(
                tool="todo", ok=False, message=str(exc),
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
    elif op == "add":
        try:
            additions = _normalize_todo_items(items if items is not None else [])
        except ValueError as exc:
            return ToolResult(
                tool="todo", ok=False, message=str(exc),
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
        known = {item["id"] for item in current}
        for item in additions:
            if item["id"] in known:
                item["id"] = f"{item['id']}-{uuid.uuid4().hex[:4]}"
            current.append(item)
    elif op == "update":
        target = str(id or "").strip()
        if not target:
            return ToolResult(
                tool="todo", ok=False, message="update 需要 id",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
        found = False
        for item in current:
            if str(item.get("id")) != target:
                continue
            found = True
            if status:
                normalized = status.strip().lower()
                if normalized not in _TODO_STATUSES:
                    return ToolResult(
                        tool="todo", ok=False, message=f"无效状态：{status}",
                        elapsed_ms=int((time.perf_counter() - start) * 1000),
                    )
                item["status"] = normalized
            if content:
                item["content"] = content.strip()[:500]
        if not found:
            return ToolResult(
                tool="todo", ok=False, message=f"未找到待办：{target}",
                elapsed_ms=int((time.perf_counter() - start) * 1000),
            )
    else:
        return ToolResult(
            tool="todo", ok=False, message=f"不支持的动作：{action}",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    state = {"items": current, "updated_at": _now()}
    await redis.set(key, json.dumps(state, ensure_ascii=False), ex=TODO_TTL_SECONDS)
    payload = _todo_payload(current)
    return ToolResult(
        tool="todo",
        ok=True,
        data=payload,
        message=f"待办已更新，共 {payload['total']} 项",
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


__all__ = ["ask_user", "todo"]