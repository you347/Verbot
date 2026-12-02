"""DayMind ChangeLog/Webhook → Autonomy Inbox（P2-02，默认关闭）。

是什么
------
接收 DayMind 推送的 ``create/update/delete/reschedule`` 事件（或由轮询适配器喂入），
按 ``event_id`` 去重后，把变更无损投递到 Java Autonomy Inbox
（``daymind_task_changed``）。**不直写业务表**，不读 DayMind 数据库。

安全口径
--------
- payload 只含任务短字段（operation/task_id/title/reminder_at/completed/changed_at），
  不接收任务正文、附件内容或密钥；
- 失败**不写 seen**：同批成功项才落盘，失败可重放；
- ``event_id`` 必须由 DayMind 稳定生成；同 ID 重复只投递一次；
- 状态文件原子写，损坏时从空状态恢复（不阻断服务）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from app.core.config import settings

logger = logging.getLogger(__name__)

_OPERATIONS = frozenset({"create", "update", "delete", "reschedule"})
_MAX_SEEN = 1000


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


class DayMindChangeLogService:
    """ChangeLog 去重 + Inbox 投递（依赖可注入，便于单测）。"""

    def __init__(
        self,
        *,
        state_path: Optional[Path] = None,
        inbox_client: Any = None,
        enabled: Optional[bool] = None,
        user_id: Optional[int] = None,
        goal_id: Optional[int] = None,
        clock: Callable[[], str] = _now_iso,
    ) -> None:
        self._state_path = state_path or settings.resolved_daymind_changes_state_path
        self._inbox_client = inbox_client
        self._enabled = enabled
        self._user_id = user_id
        self._goal_id = goal_id
        self._clock = clock
        self._state: dict[str, Any] = {"version": 1, "seen": {}}
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return bool(self._enabled)
        return bool(
            settings.autonomy_enabled
            and settings.daymind_changes_enabled
            and settings.daymind_inbox_user_id > 0
            and settings.daymind_inbox_goal_id > 0
        )

    def _user(self) -> int:
        return int(self._user_id if self._user_id is not None
                   else settings.daymind_inbox_user_id)

    def _goal(self) -> int:
        return int(self._goal_id if self._goal_id is not None
                   else settings.daymind_inbox_goal_id)

    def _client(self) -> Any:
        if self._inbox_client is not None:
            return self._inbox_client
        from app.services.kernel_inbox import get_kernel_inbox_client

        return get_kernel_inbox_client()

    async def apply_changes(
        self, changes: Sequence[Mapping[str, Any]]
    ) -> dict[str, Any]:
        """投递一批变更；返回 created/deduplicated/failed/skipped 计数。"""
        summary = {
            "enabled": self.enabled, "scanned": len(changes), "created": 0,
            "deduplicated": 0, "failed": 0, "skipped": 0,
        }
        if not self.enabled:
            summary["skipped"] = len(changes)
            return summary
        if self._user() <= 0 or self._goal() <= 0:
            summary["skipped"] = len(changes)
            logger.warning("DayMind ChangeLog 未配置 user_id/goal_id，拒绝入队")
            return summary

        await self._load()
        seen = self._state["seen"]
        for raw in changes:
            change = _normalize(raw)
            if change is None:
                summary["skipped"] += 1
                continue
            event_id = change["event_id"]
            if event_id in seen:
                summary["deduplicated"] += 1
                continue
            source_id = f"daymind:change:{event_id}"
            payload = {
                "operation": change["operation"],
                "task_id": change["task_id"],
                "title": change["title"],
                "completed": change["completed"],
            }
            if change.get("reminder_at"):
                payload["reminder_at"] = change["reminder_at"]
            if change.get("changed_at"):
                payload["changed_at"] = change["changed_at"]
            try:
                result = await self._client().create_event(
                    user_id=self._user(),
                    goal_id=self._goal(),
                    event_type="daymind_task_changed",
                    source="daymind",
                    source_id=source_id,
                    payload=payload,
                )
            except Exception as exc:  # noqa: BLE001 - 单条失败不写 seen，可重放
                summary["failed"] += 1
                logger.warning(
                    "DayMind ChangeLog 入队失败：event_id=%s error=%s",
                    event_id, type(exc).__name__,
                )
                continue
            seen[event_id] = self._clock()
            if bool((result or {}).get("deduplicated")):
                summary["deduplicated"] += 1
            else:
                summary["created"] += 1

        if len(seen) > _MAX_SEEN:
            self._state["seen"] = dict(list(seen.items())[-_MAX_SEEN:])
        await self._save()
        return summary

    async def _load(self) -> None:
        async with self._lock:
            if not self._state_path.exists():
                return
            try:
                raw = json.loads(
                    await asyncio.to_thread(self._state_path.read_text, encoding="utf-8"))
            except Exception:  # noqa: BLE001 - 损坏状态不阻断新事件
                logger.warning("DayMind ChangeLog 状态读取失败，使用空状态")
                return
            if isinstance(raw, dict) and isinstance(raw.get("seen"), dict):
                self._state = {"version": 1, "seen": raw["seen"]}

    async def _save(self) -> None:
        async with self._lock:
            snapshot = json.loads(json.dumps(self._state, ensure_ascii=False))
            await asyncio.to_thread(
                _atomic_write, self._state_path,
                json.dumps(snapshot, ensure_ascii=False, indent=2),
            )


def _normalize(raw: Mapping[str, Any]) -> Optional[dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    event_id = str(raw.get("event_id") or "").strip()
    operation = str(raw.get("operation") or "").strip().lower()
    task_id = str(raw.get("task_id") or "").strip()
    if not event_id or len(event_id) > 128:
        return None
    if operation not in _OPERATIONS:
        return None
    if not task_id or len(task_id) > 64:
        return None
    title = str(raw.get("title") or "").strip()[:200]
    reminder_at = str(raw.get("reminder_at") or "").strip()[:64]
    changed_at = str(raw.get("changed_at") or "").strip()[:64]
    return {
        "event_id": event_id,
        "operation": operation,
        "task_id": task_id,
        "title": title,
        "reminder_at": reminder_at,
        "changed_at": changed_at,
        "completed": bool(raw.get("completed")),
    }


_service: Optional[DayMindChangeLogService] = None


def get_daymind_change_service() -> DayMindChangeLogService:
    global _service
    if _service is None:
        _service = DayMindChangeLogService()
    return _service


def reset_daymind_change_service() -> None:
    global _service
    _service = None