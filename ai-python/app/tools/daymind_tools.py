"""本文件用途
------------
DayMind 日程/习惯编排工具：把 Verbot 的任务拆解结果落到 DayMind（本机日程应用），
并提供查询、改期、删除、习惯打卡、到点提醒拉取能力。

依据契约
--------
- DayMind 对外接口：``DayMind/docs/AGENT_API.md``（Bearer ``dmak_`` 鉴权 + ``{ok,data,error}`` 信封）
- Verbot 工具规范：``app/tools/base.py``（``ToolResult`` / 门禁 / 限流）
- ``app/tools/registry.py``：``ToolSpec`` 元数据 + ``handler`` 绑定
- ``doc/安全沙箱设计.md`` §3.4：工具调用前过 ``assert_tool_invokable``

关键约定
--------
- **未配置视为软失败**：``DAYMIND_API_KEY`` 缺失时返回 ``ok=False`` + 可播报的提示，
  不抛异常、不影响其他工具。
- **不走出站白名单**：DayMind 是用户本机固定服务（默认 ``http://127.0.0.1:3000``），
  属受信内部端点；URL 不接受外部输入拼接，故不套用 ``net_guard``（该守卫用于用户可控 URL）。
- **失败不伪造**：DayMind 返回业务错误时原样透传 ``error.message``（如「任务不存在」）；
  网络/5xx 抛 ``UpstreamError``（50001 / 502），由统一异常处理转成可播报文案。
- 时间格式：日期 ``YYYY-MM-DD``、时间 ``HH:mm``、提醒 ``YYYY-MM-DDTHH:mm``（本地时区）。
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from app.core.http import internal_async_client
from app.schemas.common import UpstreamError
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

logger = logging.getLogger(__name__)

#: DayMind 服务地址（本机固定端点，不接受用户输入覆盖路径）
_DEFAULT_BASE_URL = "http://127.0.0.1:3000"
#: 单次请求超时（秒）；DayMind 本机响应通常在毫秒级
_TIMEOUT_SECONDS = 10.0

_TOOL_CODES = (
    "daymind_query_schedule",
    "daymind_create_task",
    "daymind_update_task",
    "daymind_delete_task",
    "daymind_create_habit",
    "daymind_check_habit",
    "daymind_due_reminders",
)


def _base_url() -> str:
    return os.getenv("DAYMIND_BASE_URL", _DEFAULT_BASE_URL).rstrip("/")


def _api_key() -> str:
    return os.getenv("DAYMIND_API_KEY", "").strip()


def _missing_key(tool: str, start: float) -> ToolResult:
    """未配置 Key 的软失败：告诉用户怎么配，而不是冒泡成 500。"""
    return ToolResult(
        tool=tool,
        ok=False,
        message="DayMind 尚未接入：请设置环境变量 DAYMIND_API_KEY（在 DayMind「系统设置 → 智能体接入」创建）",
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


async def _request(method: str, path: str, payload: Optional[dict[str, Any]] = None) -> Any:
    """调用 DayMind 接口并拆 ``{ok,data,error}`` 信封。

    Raises:
        UpstreamError: 网络失败 / 5xx / 响应不是合法信封。
    """
    url = f"{_base_url()}{path}"
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Content-Type": "application/json",
    }
    try:
        # R-04：DayMind 是本机固定服务（默认 127.0.0.1:3000），走内部工厂
        # （trust_env=False），不读取宿主 HTTP(S)_PROXY/NO_PROXY。
        async with internal_async_client(timeout=_TIMEOUT_SECONDS) as client:
            response = await client.request(method, url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("DayMind 请求失败：%s %s（%s）", method, path, type(exc).__name__)
        raise UpstreamError("日程服务暂时不可用，请确认 DayMind 正在运行") from exc

    try:
        body = response.json()
    except ValueError as exc:
        raise UpstreamError("日程服务返回了无法解析的内容") from exc

    if not isinstance(body, dict) or "ok" not in body:
        raise UpstreamError("日程服务返回格式不符合约定")

    if body.get("ok"):
        return body.get("data")

    error = body.get("error") or {}
    message = str(error.get("message") or "日程服务拒绝了这次操作")
    # 业务错误（任务不存在/参数不合法/鉴权失效）都作为软失败交给上层播报
    raise _DayMindBusinessError(message, status=response.status_code, code=str(error.get("code") or ""))


class _DayMindBusinessError(Exception):
    """DayMind 明确返回的业务错误（非网络问题），message 可直接播报。"""

    def __init__(self, message: str, *, status: int, code: str) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _business_failure(tool: str, exc: _DayMindBusinessError, start: float) -> ToolResult:
    return ToolResult(
        tool=tool,
        ok=False,
        message=exc.message,
        data={"daymind_code": exc.code, "status": exc.status},
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


def _trim_task(task: dict[str, Any]) -> dict[str, Any]:
    """只保留对编排有用的字段，避免把无关数据塞进 LLM 上下文。"""
    return {
        "id": task.get("id"),
        "date": task.get("date"),
        "time": task.get("time"),
        "title": task.get("title"),
        "desc": task.get("desc", ""),
        "completed": bool(task.get("completed")),
        "priority": task.get("priority", "medium"),
        "reminder_at": task.get("reminderAt"),
        "repeat_rule": task.get("repeatRule", "none"),
    }


def _parse_date(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d")


async def daymind_query_schedule(
    date: Optional[str] = None,
    days: int = 1,
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """查询指定日期起的日程与习惯打卡状态。

    Args:
        date: 起始日期 ``YYYY-MM-DD``，缺省为今天。
        days: 覆盖天数（1–7），缺省 1。
    """
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_query_schedule")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_query_schedule", start_ts)

    start_date = date or datetime.now().strftime("%Y-%m-%d")
    span = max(1, min(int(days or 1), 7))
    try:
        start_day = _parse_date(start_date)
    except ValueError:
        return ToolResult(
            tool="daymind_query_schedule",
            ok=False,
            message="日期格式应为 YYYY-MM-DD",
            elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
        )

    end_date = (start_day + timedelta(days=span - 1)).strftime("%Y-%m-%d")
    try:
        tasks = await _request("GET", "/api/tasks") or []
        habits = await _request("GET", "/api/habits") or []
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_query_schedule", exc, start_ts)

    in_range = [task for task in tasks if start_date <= str(task.get("date", "")) <= end_date]
    today = datetime.now().strftime("%Y-%m-%d")
    return ToolResult(
        tool="daymind_query_schedule",
        ok=True,
        data={
            "range": {"start": start_date, "end": end_date},
            "tasks": [_trim_task(task) for task in in_range],
            "habits": [
                {
                    "id": habit.get("id"),
                    "name": habit.get("name"),
                    "checked_today": today in (habit.get("checks") or []),
                }
                for habit in habits
            ],
        },
        message=f"共 {len(in_range)} 条任务",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


async def daymind_create_task(
    title: str,
    date: str,
    time_key: str,
    desc: str = "",
    priority: str = "medium",
    repeat_rule: str = "none",
    reminder_at: Optional[str] = None,
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """在 DayMind 创建任务（可重复、可带提醒）。

    Args:
        title: 任务标题（≤80 字）。
        date: 日期 ``YYYY-MM-DD``。
        time_key: 时间 ``HH:mm``（参数名避开 ``time`` 模块）。
        desc: 一句话说明。
        priority: low / medium / high。
        repeat_rule: none / daily / weekdays / weekly；非 none 时 DayMind 展开 30 天。
        reminder_at: 提醒时间 ``YYYY-MM-DDTHH:mm``（可选）。
    """
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_create_task")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_create_task", start_ts)

    payload = {
        "title": title.strip(),
        "date": date,
        "time": time_key,
        "desc": desc or "",
        "priority": priority if priority in ("low", "medium", "high") else "medium",
        "repeatRule": repeat_rule if repeat_rule in ("none", "daily", "weekdays", "weekly") else "none",
        "reminderAt": reminder_at or None,
    }
    try:
        created = await _request("POST", "/api/tasks", payload)
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_create_task", exc, start_ts)

    tasks = created if isinstance(created, list) else [created]
    return ToolResult(
        tool="daymind_create_task",
        ok=True,
        data={
            "created_count": len(tasks),
            "tasks": [_trim_task(task) for task in tasks],
        },
        message=f"已创建 {len(tasks)} 条任务",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


class DayMindNotConfigured(RuntimeError):
    """DayMind 未配置 API Key。"""


async def create_daymind_reminder(
    *,
    title: str,
    description: str,
    reminder_at: datetime,
    dedupe_marker: str = "",
) -> dict[str, Any]:
    """发送一条 DayMind 灵动岛通知；同一 dedupeKey 由服务端幂等去重。"""
    if not _api_key():
        raise DayMindNotConfigured("DAYMIND_API_KEY 未配置")

    payload: dict[str, Any] = {
        "title": title.strip()[:80] or "任务回顾",
        "body": description,
        "level": "info",
        "expiresAt": (reminder_at + timedelta(hours=24)).astimezone(timezone.utc).isoformat(),
    }
    dedupe_key = dedupe_marker.strip().strip("[]")
    if dedupe_key:
        payload["dedupeKey"] = dedupe_key[:160]

    created = await _request("POST", "/api/notifications", payload)
    return created if isinstance(created, dict) else {}


async def daymind_update_task(
    task_id: str,
    title: Optional[str] = None,
    date: Optional[str] = None,
    time_key: Optional[str] = None,
    completed: Optional[bool] = None,
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """修改已有任务（改期/改名/标记完成）。只传需要改的字段。"""
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_update_task")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_update_task", start_ts)

    payload: dict[str, Any] = {}
    if title is not None:
        payload["title"] = title
    if date is not None:
        payload["date"] = date
    if time_key is not None:
        payload["time"] = time_key
    if completed is not None:
        payload["completed"] = bool(completed)
    if not payload:
        return ToolResult(
            tool="daymind_update_task",
            ok=False,
            message="没有要修改的字段",
            elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
        )

    try:
        updated = await _request("PATCH", f"/api/tasks/{task_id}", payload)
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_update_task", exc, start_ts)

    return ToolResult(
        tool="daymind_update_task",
        ok=True,
        data={"task": _trim_task(updated) if isinstance(updated, dict) else updated},
        message="已更新任务",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


async def daymind_delete_task(task_id: str, *, agent_id: Optional[int] = None) -> ToolResult:
    """删除任务（不可恢复，调用前请确认用户意图）。"""
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_delete_task")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_delete_task", start_ts)

    try:
        await _request("DELETE", f"/api/tasks/{task_id}")
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_delete_task", exc, start_ts)

    return ToolResult(
        tool="daymind_delete_task",
        ok=True,
        data={"id": task_id},
        message="已删除任务",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


async def daymind_create_habit(
    name: str,
    icon: str = "Droplets",
    color: str = "blue",
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """创建每日习惯（如「每天喝水」「阅读 20 分钟」），同名已存在时返回提示。"""
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_create_habit")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_create_habit", start_ts)

    valid_icon = icon if icon in (
        "Droplets", "BookOpen", "Dumbbell", "Moon", "Pill", "PenLine", "Apple", "Bike"
    ) else "Droplets"
    valid_color = color if color in ("blue", "purple", "green", "rose", "slate") else "blue"

    try:
        habit = await _request(
            "POST",
            "/api/habits",
            {"name": name.strip(), "icon": valid_icon, "color": valid_color},
        )
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_create_habit", exc, start_ts)

    return ToolResult(
        tool="daymind_create_habit",
        ok=True,
        data={
            "id": habit.get("id") if isinstance(habit, dict) else None,
            "name": habit.get("name") if isinstance(habit, dict) else name,
        },
        message="已创建习惯",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


async def daymind_check_habit(
    habit: str,
    date: Optional[str] = None,
    checked: Optional[bool] = None,
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """按习惯名打卡/取消打卡（``checked`` 省略表示切换）。"""
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_check_habit")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_check_habit", start_ts)

    target_date = date or datetime.now().strftime("%Y-%m-%d")
    try:
        habits = await _request("GET", "/api/habits") or []
        matched = next(
            (item for item in habits if str(item.get("name", "")).strip().lower() == habit.strip().lower()),
            None,
        )
        if matched is None:
            return ToolResult(
                tool="daymind_check_habit",
                ok=False,
                message=f"没有找到名为「{habit}」的习惯",
                elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
            )
        body: dict[str, Any] = {"date": target_date}
        if checked is not None:
            body["checked"] = bool(checked)
        result = await _request("POST", f"/api/habits/{matched['id']}/toggle", body)
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_check_habit", exc, start_ts)

    is_checked = bool(result.get("checked")) if isinstance(result, dict) else bool(checked)
    return ToolResult(
        tool="daymind_check_habit",
        ok=True,
        data={"habit": matched.get("name"), "date": target_date, "checked": is_checked},
        message=f"{'已打卡' if is_checked else '已取消打卡'}「{matched.get('name')}」",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


async def list_daymind_tasks() -> list[dict[str, Any]]:
    """只读拉取 DayMind 任务快照，供后台事件适配器使用。"""
    if not _api_key():
        raise DayMindNotConfigured("DAYMIND_API_KEY 未配置")
    tasks = await _request("GET", "/api/tasks")
    return tasks if isinstance(tasks, list) else []


async def daymind_due_reminders(window_minutes: int = 15, *, agent_id: Optional[int] = None) -> ToolResult:
    """拉取未来 N 分钟内到点的未完成任务（供 Verbot 定时轮询并做桌面/语音提醒）。"""
    start_ts = time.perf_counter()
    assert_tool_invokable("daymind_due_reminders")
    enforce_rate_limit(agent_id)

    if not _api_key():
        return _missing_key("daymind_due_reminders", start_ts)

    window = max(1, min(int(window_minutes or 15), 180))
    now = datetime.now()
    deadline = now + timedelta(minutes=window)

    try:
        tasks = await _request("GET", "/api/tasks") or []
    except _DayMindBusinessError as exc:
        return _business_failure("daymind_due_reminders", exc, start_ts)

    due: list[dict[str, Any]] = []
    for task in tasks:
        if task.get("completed"):
            continue
        reminder = task.get("reminderAt")
        if not reminder:
            continue
        try:
            moment = datetime.strptime(str(reminder)[:16], "%Y-%m-%dT%H:%M")
        except ValueError:
            continue
        if now <= moment <= deadline:
            due.append(_trim_task(task))

    return ToolResult(
        tool="daymind_due_reminders",
        ok=True,
        data={"window_minutes": window, "count": len(due), "tasks": due},
        message=f"未来 {window} 分钟有 {len(due)} 条提醒",
        elapsed_ms=int((time.perf_counter() - start_ts) * 1000),
    )


__all__ = [
    "DayMindNotConfigured",
    "create_daymind_reminder",
    "daymind_query_schedule",
    "daymind_create_task",
    "daymind_update_task",
    "daymind_delete_task",
    "daymind_create_habit",
    "daymind_check_habit",
    "daymind_due_reminders",
    "list_daymind_tasks",
]
