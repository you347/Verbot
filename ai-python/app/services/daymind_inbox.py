"""DayMind 到期提醒 → Verbot Autonomy Inbox（只读轮询，默认关闭）。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

Fetcher = Callable[[], Awaitable[list[dict[str, Any]]]]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_local(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo or timezone.utc)
    return parsed.astimezone(timezone.utc)


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 同进程并发轮询也可能同时写：pid 不够，必须带随机后缀，否则临时文件撞名。
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


class DayMindInboxService:
    def __init__(
        self,
        *,
        state_path: Optional[Path] = None,
        clock: Callable[[], datetime] = _now_utc,
        fetcher: Optional[Fetcher] = None,
        inbox_client: Any = None,
    ) -> None:
        self._state_path = state_path or settings.resolved_daymind_inbox_state_path
        self._clock = clock
        self._fetcher = fetcher
        self._inbox_client = inbox_client
        self._state: dict[str, Any] = {"version": 1, "seen": {}, "last_scan_at": None}
        self._lock = asyncio.Lock()
        # 扫描 + 写 seen 必须整体串行：同进程并发 poll_due 否则会重复入队。
        self._poll_lock = asyncio.Lock()
        self._loop_task: Optional[asyncio.Task[None]] = None

    @property
    def enabled(self) -> bool:
        return bool(
            settings.autonomy_enabled
            and settings.daymind_inbox_enabled
            and settings.daymind_inbox_user_id > 0
            and settings.daymind_inbox_goal_id > 0
        )

    async def start(self) -> None:
        if not self.enabled or self._loop_task is not None:
            return
        self._loop_task = asyncio.create_task(self._run(), name="daymind-inbox-loop")
        logger.info("DayMind 到期事件适配已启动：轮询=%ss", settings.daymind_inbox_poll_seconds)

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
        except Exception:  # noqa: BLE001 - 关闭阶段不影响其它资源
            logger.warning("DayMind Inbox 循环异常退出", exc_info=True)

    async def _run(self) -> None:
        interval = max(5, int(settings.daymind_inbox_poll_seconds))
        while True:
            await asyncio.sleep(interval)
            try:
                summary = await self.poll_due()
                if summary.get("created") or summary.get("failed"):
                    logger.info("DayMind Inbox 轮询：created=%s failed=%s", summary.get("created"), summary.get("failed"))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 后台循环必须自愈
                logger.warning("DayMind Inbox 轮询异常", exc_info=True)

    async def poll_due(self) -> dict[str, Any]:
        """串行执行一次到期扫描；并发调用共用同一锁，避免重复入队/临时文件撞名。"""
        if not self.enabled:
            return {"enabled": False, "scanned": 0, "created": 0, "deduplicated": 0, "skipped": 0, "failed": 0}
        async with self._poll_lock:
            return await self._poll_due_unlocked()

    async def _poll_due_unlocked(self) -> dict[str, Any]:
        if not self.enabled:
            return {"enabled": False, "scanned": 0, "created": 0, "deduplicated": 0, "skipped": 0, "failed": 0}
        await self._load()
        tasks = await self._fetch_tasks()
        now = self._clock()
        lookback = timedelta(minutes=max(0, settings.daymind_inbox_lookback_minutes))
        window = timedelta(minutes=max(1, settings.daymind_inbox_window_minutes))
        grace = timedelta(minutes=max(1, settings.daymind_inbox_grace_minutes))
        created = deduplicated = skipped = failed = 0
        seen = self._state["seen"]

        for task in tasks:
            if not isinstance(task, dict) or task.get("completed"):
                skipped += 1
                continue
            reminder_at = _parse_local(task.get("reminderAt"))
            if reminder_at is None or not (now - lookback <= reminder_at <= now + window):
                skipped += 1
                continue
            task_id = str(task.get("id") or "").strip()
            if not task_id:
                skipped += 1
                continue
            source_id = f"task:{task_id}:reminder:{task.get('reminderAt')}"
            if source_id in seen:
                deduplicated += 1
                continue
            payload: dict[str, Any] = {
                "goal_id": settings.daymind_inbox_goal_id,
                "daymind_task_id": task_id,
                "risk": "low",
                "urgent": False,
                "expires_at": _iso(reminder_at + grace),
                "summary": str(task.get("title") or "DayMind 到期提醒"),
            }
            if settings.daymind_inbox_agent_id > 0:
                payload["agent_id"] = settings.daymind_inbox_agent_id
            try:
                result = await self._client().create_event(
                    user_id=settings.daymind_inbox_user_id,
                    goal_id=settings.daymind_inbox_goal_id,
                    event_type="daymind_reminder_due",
                    source="daymind",
                    source_id=source_id,
                    payload=payload,
                )
            except Exception as exc:  # noqa: BLE001 - 单条失败不阻塞其它提醒
                failed += 1
                logger.warning("DayMind 到期事件入队失败：task_id=%s error=%s", task_id, type(exc).__name__)
                continue
            seen[source_id] = _iso(now)
            if bool((result or {}).get("deduplicated")):
                deduplicated += 1
            else:
                created += 1

        if len(seen) > 500:
            seen = dict(list(seen.items())[-500:])
        self._state["seen"] = seen
        self._state["last_scan_at"] = _iso(now)
        await self._save()
        return {
            "enabled": True,
            "scanned": len(tasks),
            "created": created,
            "deduplicated": deduplicated,
            "skipped": skipped,
            "failed": failed,
        }

    async def _fetch_tasks(self) -> list[dict[str, Any]]:
        if self._fetcher is not None:
            return await self._fetcher()
        from app.tools.daymind_tools import list_daymind_tasks

        return await list_daymind_tasks()

    def _client(self) -> Any:
        if self._inbox_client is not None:
            return self._inbox_client
        from app.services.kernel_inbox import get_kernel_inbox_client

        return get_kernel_inbox_client()

    async def _load(self) -> None:
        async with self._lock:
            if not self._state_path.exists():
                return
            try:
                raw = json.loads(await asyncio.to_thread(self._state_path.read_text, encoding="utf-8"))
            except Exception:  # noqa: BLE001 - 损坏状态不阻断轮询
                logger.warning("DayMind Inbox 状态读取失败，使用空状态", exc_info=True)
                return
            if isinstance(raw, dict) and isinstance(raw.get("seen"), dict):
                self._state = {"version": 1, "seen": raw["seen"], "last_scan_at": raw.get("last_scan_at")}

    async def _save(self) -> None:
        async with self._lock:
            snapshot = json.loads(json.dumps(self._state, ensure_ascii=False))
            await asyncio.to_thread(
                _atomic_write,
                self._state_path,
                json.dumps(snapshot, ensure_ascii=False, indent=2),
            )


_service: Optional[DayMindInboxService] = None


def get_daymind_inbox_service() -> DayMindInboxService:
    global _service
    if _service is None:
        _service = DayMindInboxService()
    return _service


def reset_daymind_inbox_service() -> None:
    global _service
    _service = None
