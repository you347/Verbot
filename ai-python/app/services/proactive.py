"""本地主动提醒：任务小结、延迟回顾与久坐关怀。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

_STATE_VERSION = 1
_NOTE_HEADER = "# 近期任务小结\n\n> 后台自动维护，仅保留最近条目；不进入 Agent 上下文。\n"
_CARE_MESSAGES = (
    "你已经连续工作一小时了，起来喝口水，顺便活动一下吧。",
    "久坐一小时啦，伸个懒腰，看看远处，让眼睛休息一下。",
    "该休息一下了：喝点水，走动两步，再回来继续。",
)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _clean_text(value: Any, limit: int = 600) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _first_text(*values: Any, limit: int = 600, default: str = "") -> str:
    for value in values:
        text = _clean_text(value, limit=limit)
        if text:
            return text
    return default


def _status_label(status: str) -> str:
    return {
        "done": "完成",
        "completed": "完成",
        "error": "失败",
        "failed": "失败",
        "cancelled": "已停止",
        "stopped": "已停止",
        "timeout": "超时",
    }.get(status, status or "已结束")


def _default_suggestion(status: str) -> str:
    if status in {"done", "completed"}:
        return "先复核产出与关键结论，再决定是否进入下一步。"
    if status in {"error", "failed", "timeout"}:
        return "根据错误信息调整参数或补充上下文后重试。"
    return "需要时从当前进度重新发起。"


def _task_title(task: dict[str, Any]) -> str:
    return _first_text(task.get("title"), task.get("input_text"), limit=80) or f"任务 {task.get('task_id', '')}"


def _task_summary(task: dict[str, Any]) -> str:
    report = task.get("work_report") if isinstance(task.get("work_report"), dict) else {}
    return _first_text(
        task.get("result_summary"),
        task.get("summary"),
        task.get("final_answer"),
        report.get("summary"),
        default="未生成结果摘要。",
    )


def _task_problem(task: dict[str, Any]) -> str:
    report = task.get("work_report") if isinstance(task.get("work_report"), dict) else {}
    problems = report.get("problems") or report.get("risks") or report.get("issues")
    if isinstance(problems, list):
        problems = "；".join(_clean_text(item, 160) for item in problems if _clean_text(item, 160))
    return _first_text(task.get("error"), task.get("error_message"), problems, default="未见明确阻塞。")


def _task_suggestion(task: dict[str, Any]) -> str:
    report = task.get("work_report") if isinstance(task.get("work_report"), dict) else {}
    return _first_text(
        task.get("next_steps"),
        report.get("next_steps"),
        report.get("suggestion"),
        default=_default_suggestion(str(task.get("status") or "")),
    )


def build_task_note_entry(task: dict[str, Any], completed_at: datetime) -> str:
    title = _task_title(task)
    status = _status_label(str(task.get("status") or ""))
    local_time = completed_at.astimezone().strftime("%Y-%m-%d %H:%M")
    task_id = task.get("task_id", "-")
    run_id = task.get("run_id") or "-"
    return (
        f"## {local_time} · {title}\n"
        f"- 状态：{status}\n"
        f"- 现状：{_task_summary(task)}\n"
        f"- 问题：{_task_problem(task)}\n"
        f"- 建议：{_task_suggestion(task)}\n"
        f"- 定位：task_id={task_id} · run_id={run_id}"
    )


def build_reminder_text(task: dict[str, Any]) -> str:
    return _clean_text(
        f"回顾一下《{_task_title(task)}》：{_task_summary(task)} 建议：{_task_suggestion(task)} 要现在继续吗？",
        limit=500,
    )


def compute_reminder_at(
    completed_at: datetime,
    *,
    minimum_minutes: int = 18,
    maximum_minutes: int = 48,
    rng: Callable[[], float] = random.random,
) -> datetime:
    span = max(0, maximum_minutes - minimum_minutes)
    return completed_at + timedelta(minutes=minimum_minutes + span * rng())


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


class ProactiveService:
    def __init__(
        self,
        *,
        state_path: Optional[Path] = None,
        notes_dir: Optional[Path] = None,
        clock: Callable[[], datetime] = _now_utc,
        rng: Callable[[], float] = random.random,
        choice: Callable[[Any], Any] = random.choice,
        outbox_client: Any = None,
    ) -> None:
        self._state_path = state_path or settings.resolved_proactive_state_path
        self._notes_dir = notes_dir or settings.resolved_proactive_notes_dir
        self._clock = clock
        self._rng = rng
        self._choice = choice
        #: K-A12：fake client 可注入；默认惰性取 Java internal outbox 单例。
        self._outbox_client = outbox_client
        self._state: dict[str, Any] = self._empty_state()
        self._active_tasks: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._loop_task: Optional[asyncio.Task[None]] = None

    @staticmethod
    def _empty_state() -> dict[str, Any]:
        return {"version": _STATE_VERSION, "reminders": {}, "care": {}, "completed": {}}

    @property
    def enabled(self) -> bool:
        return bool(settings.proactive_enabled)

    @property
    def use_outbox(self) -> bool:
        """K-A12 开关：开启后提醒先入 Java outbox，不再直接发送。"""
        return bool(getattr(settings, "proactive_use_outbox", False))

    def _get_outbox_client(self) -> Any:
        if self._outbox_client is not None:
            return self._outbox_client
        from app.services.kernel_outbox import get_kernel_outbox_client

        return get_kernel_outbox_client()

    async def start(self) -> None:
        if not self.enabled or self._loop_task is not None:
            return
        await self._load()
        self._loop_task = asyncio.create_task(self._run(), name="proactive-reminder-loop")
        logger.info("主动提醒已启动：轮询=%ss", settings.proactive_poll_seconds)

    async def stop(self) -> None:
        task = self._loop_task
        self._loop_task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - 关闭阶段不影响其他资源
            logger.warning("主动提醒循环异常退出", exc_info=True)

    async def on_task_started(self, task: dict[str, Any]) -> None:
        if not self.enabled:
            return
        key = self._task_key(task)
        started_at = _parse_datetime(task.get("started_at")) or self._clock()
        async with self._lock:
            self._active_tasks[key] = {
                "user_id": int(task.get("user_id") or 0),
                "agent_id": int(task.get("agent_id") or 0),
                "agent_name": _clean_text(task.get("agent_name"), 80) or "Verbot",
                "session_id": _clean_text(task.get("session_id"), 80),
                "title": _task_title(task),
                "started_at": _iso(started_at),
            }

    async def on_task_finished(self, task: dict[str, Any]) -> None:
        if not self.enabled:
            return
        completed_at = _parse_datetime(task.get("completed_at")) or _parse_datetime(task.get("ended_at")) or self._clock()
        key = self._task_key(task)
        async with self._lock:
            active = self._active_tasks.pop(key, None)
            if key in self._state["completed"]:
                return
            user_id = int(task.get("user_id") or (active or {}).get("user_id") or 0)
            if user_id <= 0:
                return
            self._state["completed"][key] = _iso(completed_at)
            if len(self._state["completed"]) > 100:
                self._state["completed"] = dict(list(self._state["completed"].items())[-100:])
            due_at = compute_reminder_at(
                completed_at,
                minimum_minutes=settings.proactive_reminder_min_minutes,
                maximum_minutes=settings.proactive_reminder_max_minutes,
                rng=self._rng,
            )
            reminder = {
                "user_id": user_id,
                "task_id": task.get("task_id"),
                "run_id": task.get("run_id"),
                "agent_id": int(task.get("agent_id") or (active or {}).get("agent_id") or 0),
                "agent_name": _clean_text(task.get("agent_name") or (active or {}).get("agent_name"), 80) or "Verbot",
                "session_id": _clean_text(task.get("session_id") or (active or {}).get("session_id"), 80),
                "title": _task_title(task),
                "summary": _task_summary(task),
                "problem": _task_problem(task),
                "suggestion": _task_suggestion(task),
                "due_at": _iso(due_at),
                "created_at": _iso(completed_at),
                "status": "pending",
                "attempts": 0,
                "next_attempt_at": _iso(due_at),
                "delivered_at": None,
            }
            self._state["reminders"][str(user_id)] = reminder
            await self._save_locked()

        try:
            await self._append_note(
                user_id,
                build_task_note_entry(task, completed_at),
                dedupe_key=f"task_id={task.get('task_id')} · run_id={task.get('run_id') or '-'}",
            )
        except Exception:  # noqa: BLE001 - 小结失败不能影响任务收口
            async with self._lock:
                self._state["completed"].pop(key, None)
                await self._save_locked()
            logger.warning("写入任务小结失败：task_id=%s", task.get("task_id"), exc_info=True)

        # K-A12：开关开启时，提醒在任务收口后立即写入 Java outbox（next_attempt_at=due_at，
        # 由 dispatcher 到期投递），不再走下方旧直发路径。入队失败保留 pending 供轮询重试。
        if self.use_outbox:
            await self._queue_reminder(reminder)

        started_at = _parse_datetime((active or {}).get("started_at")) or _parse_datetime(task.get("started_at"))
        if started_at is not None:
            await self._maybe_send_care_reminder(
                user_id=user_id,
                agent_id=reminder["agent_id"],
                session_id=reminder["session_id"],
                started_at=started_at,
            )

    async def dispatch_due(self) -> None:
        if not self.enabled:
            return
        if self.use_outbox:
            await self._dispatch_due_to_outbox()
            return
        now = self._clock()
        due: list[dict[str, Any]] = []
        async with self._lock:
            for reminder in self._state["reminders"].values():
                if reminder.get("status") != "pending":
                    continue
                due_at = _parse_datetime(reminder.get("due_at")) or now
                next_attempt = _parse_datetime(reminder.get("next_attempt_at")) or due_at
                if due_at <= now and next_attempt <= now:
                    reminder["status"] = "delivering"
                    due.append(reminder)
            if due:
                await self._save_locked()

        for reminder in due:
            delivered, error = await self._deliver(reminder)
            async with self._lock:
                if delivered:
                    reminder["status"] = "delivered"
                    reminder["delivered_at"] = _iso(self._clock())
                    reminder.pop("last_error", None)
                else:
                    attempts = int(reminder.get("attempts") or 0) + 1
                    reminder["attempts"] = attempts
                    reminder["last_error"] = _clean_text(error, 300)
                    if attempts >= 5:
                        reminder["status"] = "failed"
                    else:
                        reminder["status"] = "pending"
                        retry_at = self._clock() + timedelta(seconds=min(30 * (2 ** (attempts - 1)), 300))
                        reminder["next_attempt_at"] = _iso(retry_at)
                await self._save_locked()

    async def _dispatch_due_to_outbox(self) -> None:
        """K-A12：重试尚未入队的提醒（首次入队在 on_task_finished 完成）。

        入队失败沿用旧路径的 attempts/退避；入队成功后本地状态置 ``queued``，
        后续由 ``kernel_outbox.OutboxDispatcher`` 负责 DayMind/WS 投递。
        首次入队已成功/已过期/已失败的提醒不会重复入队（dedupe_key 仍由 Java 兜底）。
        """
        now = self._clock()
        due: list[dict[str, Any]] = []
        async with self._lock:
            for reminder in self._state["reminders"].values():
                if reminder.get("status") != "pending":
                    continue
                due_at = _parse_datetime(reminder.get("due_at")) or now
                next_attempt = _parse_datetime(reminder.get("next_attempt_at")) or due_at
                if next_attempt <= now:
                    reminder["status"] = "enqueueing"
                    due.append(reminder)
            if due:
                await self._save_locked()

        for reminder in due:
            await self._queue_reminder(reminder)

    async def _queue_reminder(self, reminder: dict[str, Any]) -> bool:
        """尝试写入 outbox：成功置 ``queued``；失败按 attempts 退避（≥5 次置 failed）。"""
        try:
            await self._enqueue_reminder(reminder)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - Java 不可用时保留提醒并退避
            async with self._lock:
                attempts = int(reminder.get("attempts") or 0) + 1
                reminder["attempts"] = attempts
                reminder["last_error"] = _clean_text(type(exc).__name__, 300)
                if attempts >= 5:
                    reminder["status"] = "failed"
                    retry_at = self._clock()
                else:
                    reminder["status"] = "pending"
                    retry_at = self._clock() + timedelta(
                        seconds=min(30 * (2 ** (attempts - 1)), 300)
                    )
                    reminder["next_attempt_at"] = _iso(retry_at)
                await self._save_locked()
            logger.warning(
                "提醒入 Outbox 失败：user_id=%s task_id=%s attempts=%s next=%s",
                reminder.get("user_id"),
                reminder.get("task_id"),
                attempts,
                retry_at.isoformat(timespec="seconds"),
            )
            return False
        async with self._lock:
            reminder["status"] = "queued"
            reminder["queued_at"] = _iso(self._clock())
            reminder.pop("last_error", None)
            await self._save_locked()
        return True

    async def _enqueue_reminder(self, reminder: dict[str, Any]) -> None:
        """把一条提醒写入 Java internal outbox（dedupe_key 只依赖 id，跨重启稳定）。"""
        from app.services.kernel_outbox import build_proactive_dedupe_key

        user_id = int(reminder.get("user_id") or 0)
        if user_id <= 0:
            raise ValueError("reminder 缺少 user_id")
        dedupe_key = build_proactive_dedupe_key(
            user_id=user_id,
            task_id=reminder.get("task_id"),
            run_id=reminder.get("run_id"),
            kind="review",
        )
        due_at = _parse_datetime(reminder.get("due_at")) or self._clock()
        task_id = reminder.get("task_id")
        try:
            related_task_id = int(task_id)
        except (TypeError, ValueError):
            related_task_id = None
        data = await self._get_outbox_client().enqueue_message(
            user_id=user_id,
            channel="daymind",
            priority="low",
            title=f"任务回顾：{reminder.get('title') or '任务'}",
            body=build_reminder_text(reminder),
            dedupe_key=dedupe_key,
            next_attempt_at=due_at,
            expires_at=due_at + timedelta(hours=24),
            related_task_id=related_task_id if (related_task_id or 0) > 0 else None,
        )
        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict) or message.get("id") is None:
            raise RuntimeError("Outbox 入队响应缺少 message.id")
        reminder["dedupe_key"] = dedupe_key
        reminder["outbox_id"] = int(message["id"])

    async def _deliver(self, reminder: dict[str, Any]) -> tuple[bool, str]:
        try:
            from app.tools.daymind_tools import create_daymind_reminder

            marker = f"[verbot-proactive:{reminder.get('task_id')}:{reminder.get('run_id')}]"
            await create_daymind_reminder(
                title=f"任务回顾：{reminder['title']}",
                description=f"{marker} {reminder['summary']} 建议：{reminder['suggestion']}",
                reminder_at=_parse_datetime(reminder["due_at"]) or self._clock(),
                dedupe_marker=marker,
            )
            return True, ""
        except Exception as exc:  # noqa: BLE001 - DayMind 不可用时回退 Verbot 通知
            daymind_error = f"{type(exc).__name__}: {_clean_text(exc, 200)}"

        try:
            from app.routers.ws import get_connection_manager
            from app.schemas.ws_events import build_notification

            event = build_notification(
                notification_type="task_review",
                agent_id=int(reminder.get("agent_id") or 0),
                agent_name=str(reminder.get("agent_name") or "Verbot"),
                title="任务回顾",
                content=build_reminder_text(reminder),
                priority="low",
            )
            sent = await get_connection_manager().send_to_user(int(reminder["user_id"]), event)
            if sent:
                return True, ""
            return False, f"DayMind 不可用（{daymind_error}）；Verbot 用户离线"
        except Exception as exc:  # noqa: BLE001 - 提醒失败只记录，不影响主任务
            return False, f"DayMind 不可用（{daymind_error}）；Verbot 通知失败：{type(exc).__name__}"

    async def _maybe_send_care_reminder(
        self,
        *,
        user_id: int,
        agent_id: int,
        session_id: str,
        started_at: datetime,
    ) -> None:
        if not self.enabled or user_id <= 0:
            return
        from app.routers.ws import get_connection_manager

        manager = get_connection_manager()
        if not manager.is_user_online(user_id):
            return
        now = self._clock()
        threshold = timedelta(minutes=settings.proactive_care_after_minutes)
        if now - started_at < threshold:
            return
        cooldown = timedelta(minutes=settings.proactive_care_cooldown_minutes)
        async with self._lock:
            last_sent = _parse_datetime((self._state["care"].get(str(user_id)) or {}).get("last_sent_at"))
            if last_sent is not None and now - last_sent < cooldown:
                return
            self._state["care"][str(user_id)] = {"last_sent_at": _iso(now)}
            await self._save_locked()

        try:
            from app.schemas.ws_events import build_tts_request

            event = build_tts_request(
                agent_id=agent_id,
                text=self._choice(_CARE_MESSAGES),
                session_id=session_id or f"proactive:{user_id}",
                scene="status_change",
            )
            sent = await manager.send_to_user(user_id, event)
            if not sent:
                async with self._lock:
                    self._state["care"].pop(str(user_id), None)
                    await self._save_locked()
        except Exception:  # noqa: BLE001 - TTS 失败不留下错误冷却
            async with self._lock:
                self._state["care"].pop(str(user_id), None)
                await self._save_locked()
            logger.warning("发送关怀提醒失败：user_id=%s", user_id, exc_info=True)

    async def _run(self) -> None:
        interval = max(5, int(settings.proactive_poll_seconds))
        while True:
            await asyncio.sleep(interval)
            try:
                await self.dispatch_due()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 后台循环必须自愈
                logger.warning("主动提醒轮询异常", exc_info=True)
            try:
                await self._dispatch_care_reminders()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("关怀提醒检查异常", exc_info=True)

    async def _dispatch_care_reminders(self) -> None:
        if not self._active_tasks:
            return
        async with self._lock:
            tasks = list(self._active_tasks.values())
        for task in tasks:
            started_at = _parse_datetime(task.get("started_at"))
            if started_at is None:
                continue
            await self._maybe_send_care_reminder(
                user_id=int(task["user_id"]),
                agent_id=int(task["agent_id"]),
                session_id=str(task.get("session_id") or ""),
                started_at=started_at,
            )

    async def _append_note(self, user_id: int, entry: str, *, dedupe_key: str = "") -> None:
        path = self._notes_dir / f"user-{user_id}.md"
        max_entries = max(1, int(settings.proactive_max_note_entries))

        def _write() -> None:
            existing = ""
            if path.exists():
                existing = path.read_text(encoding="utf-8")
            if dedupe_key and dedupe_key in existing:
                return
            body = existing
            if body.startswith("# 近期任务小结"):
                body = body.split("\n## ", 1)[1] if "\n## " in body else ""
            entries = ([entry] + [f"## {item}" for item in body.split("\n## ") if item.strip()])[:max_entries]
            content = _NOTE_HEADER + "\n" + "\n\n".join(entries) + "\n"
            _atomic_write_text(path, content)

        await asyncio.to_thread(_write)

    async def _load(self) -> None:
        if not self._state_path.exists():
            return
        try:
            raw = json.loads(await asyncio.to_thread(self._state_path.read_text, encoding="utf-8"))
        except Exception:  # noqa: BLE001 - 损坏状态不阻断服务启动
            logger.warning("主动提醒状态读取失败，使用空状态", exc_info=True)
            return
        if not isinstance(raw, dict):
            return
        self._state = {
            "version": _STATE_VERSION,
            "reminders": raw.get("reminders") if isinstance(raw.get("reminders"), dict) else {},
            "care": raw.get("care") if isinstance(raw.get("care"), dict) else {},
            "completed": raw.get("completed") if isinstance(raw.get("completed"), dict) else {},
        }
        for reminder in self._state["reminders"].values():
            if isinstance(reminder, dict) and reminder.get("status") in {"delivering", "enqueueing"}:
                reminder["status"] = "pending"

    async def _save_locked(self) -> None:
        state = json.loads(json.dumps(self._state, ensure_ascii=False))
        await asyncio.to_thread(_atomic_write_text, self._state_path, json.dumps(state, ensure_ascii=False, indent=2))

    @staticmethod
    def _task_key(task: dict[str, Any]) -> str:
        return f"{task.get('task_id')}:{task.get('run_id') or ''}"


_service: Optional[ProactiveService] = None


def get_proactive_service() -> ProactiveService:
    global _service
    if _service is None:
        _service = ProactiveService()
    return _service


def reset_proactive_service() -> None:
    global _service
    _service = None


__all__ = [
    "ProactiveService",
    "build_reminder_text",
    "build_task_note_entry",
    "compute_reminder_at",
    "get_proactive_service",
    "reset_proactive_service",
]
