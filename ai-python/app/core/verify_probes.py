"""本文件用途：写后校验的只读探针（真实 IO，可注入 fake 单测）。

边界
----
- 只读：不重写文件、不重复写外部服务；失败/超时一律 ``ProbeResult(False)`` 或抛异常，
  由 ``verify.verify_side_effect_async`` 保守判 unverified；
- 证据只放短字段（路径、大小、字符数、sha256 前缀、任务/习惯 ID），不放正文/密钥；
- Kwey/DayMind 探针复用各自工具模块的 HTTP 客户端（本机服务），单测 monkeypatch
  ``_call_kwey`` / ``_request`` 注入 fake，不读 token、不连真实服务。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from app.core.verify import ProbeResult


# ---------------------------------------------------------------------------
# 文件写入回读（同步；本机文件系统）
# ---------------------------------------------------------------------------


def probe_file_write(
    path_value: str,
    content: str,
    mode: str,
    expected_size: Optional[int] = None,
) -> ProbeResult:
    """只读回读：存在性 → 大小 → (mode=w) 内容一致；mode=a 只校验大小。"""
    path = Path(path_value)
    if not path.is_file():
        return ProbeResult(False, {"path": str(path)}, "回读失败：文件不存在")

    actual_size = path.stat().st_size
    evidence: dict[str, Any] = {
        "path": str(path),
        "expected_size": expected_size,
        "actual_size": actual_size,
        "mode": mode,
    }
    if expected_size is not None and actual_size != expected_size:
        return ProbeResult(False, evidence, f"回读大小不一致（{actual_size} != {expected_size}）")

    if mode == "w":
        expected = content.encode("utf-8")
        actual = path.read_bytes()
        if actual != expected:
            return ProbeResult(False, evidence, "回读内容与写入内容不一致")
        evidence["sha256_prefix"] = hashlib.sha256(actual).hexdigest()[:16]
    elif mode == "a":
        # 追加模式没有写入前内容基线，只校验存在与回报大小；不猜内容
        evidence["append_checked"] = "size_only"
    else:
        return ProbeResult(False, evidence, f"未知写入模式：{mode}")

    return ProbeResult(True, evidence, "回读一致")


# ---------------------------------------------------------------------------
# Kwey 笔记回读（异步；本机 127.0.0.1:17630）
# ---------------------------------------------------------------------------


async def probe_kwey_note(path: str, expected_text: str, *, mode: str) -> ProbeResult:
    """通过 ``kwey.read`` 只读回读笔记，校验写入/追加内容确实存在。"""
    from app.tools.kwey_tools import _call_kwey

    # max_chars 给足，避免默认截断导致误判
    max_chars = max(1000, len(expected_text or "") + 500)
    result = await _call_kwey("kwey_read", {"path": path, "max_chars": max_chars})
    if not result.ok:
        return ProbeResult(False, {"path": path}, f"Kwey 回读失败：{result.message}")

    data = result.data if isinstance(result.data, Mapping) else {}
    content = str(data.get("content") or "")
    evidence: dict[str, Any] = {"path": path, "chars": len(content), "mode": mode}
    if expected_text:
        if mode == "append":
            if expected_text not in content:
                return ProbeResult(False, evidence, "回读内容未包含追加文本")
        elif expected_text not in content:
            # write/create 可能附带 frontmatter/标题行：要求包含写入正文
            return ProbeResult(False, evidence, "回读内容与写入内容不一致")
    evidence["sha256_prefix"] = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    return ProbeResult(True, evidence, "Kwey 回读一致")


# ---------------------------------------------------------------------------
# DayMind 回读（异步；本机服务，GET 只读）
# ---------------------------------------------------------------------------


def _id_set(items: Any) -> set[str]:
    if not isinstance(items, list):
        return set()
    return {str(item.get("id")) for item in items if isinstance(item, Mapping) and item.get("id") is not None}


async def probe_daymind_tasks_created(ids: Sequence[Any]) -> ProbeResult:
    """按创建返回的 ID 回查 GET /api/tasks，确认任务真实存在。"""
    from app.tools.daymind_tools import _request

    tasks = await _request("GET", "/api/tasks") or []
    present = _id_set(tasks)
    missing = [str(task_id) for task_id in ids if str(task_id) not in present]
    evidence: dict[str, Any] = {"ids": [str(i) for i in ids], "present": len(ids) - len(missing)}
    if missing:
        return ProbeResult(False, evidence, f"回查缺失任务：{missing}")
    return ProbeResult(True, evidence, "DayMind 任务回查一致")


async def probe_daymind_task_fields(
    task_id: str, expected: Mapping[str, Any]
) -> ProbeResult:
    """回查 GET /api/tasks，逐字段比对 update 的期望值。"""
    from app.tools.daymind_tools import _request

    tasks = await _request("GET", "/api/tasks") or []
    found = None
    for task in tasks if isinstance(tasks, list) else []:
        if isinstance(task, Mapping) and str(task.get("id")) == str(task_id):
            found = task
            break
    if found is None:
        return ProbeResult(False, {"id": str(task_id)}, "回查失败：任务不存在")

    mismatches: list[str] = []
    for field, want in expected.items():
        actual = found.get(field)
        if str(actual) != str(want):
            mismatches.append(f"{field}:{actual}!={want}")
    evidence = {"id": str(task_id), "fields": list(expected)}
    if mismatches:
        return ProbeResult(False, evidence, "回查字段不一致：" + "、".join(mismatches))
    return ProbeResult(True, evidence, "DayMind 任务回查字段一致")


async def probe_daymind_task_deleted(task_id: str) -> ProbeResult:
    from app.tools.daymind_tools import _request

    tasks = await _request("GET", "/api/tasks") or []
    if str(task_id) in _id_set(tasks):
        return ProbeResult(False, {"id": str(task_id)}, "回查失败：任务仍存在（删除未生效）")
    return ProbeResult(True, {"id": str(task_id)}, "DayMind 任务已不存在")


async def probe_daymind_habit_created(habit_id: Optional[Any], name: str) -> ProbeResult:
    from app.tools.daymind_tools import _request

    habits = await _request("GET", "/api/habits") or []
    for habit in habits if isinstance(habits, list) else []:
        if not isinstance(habit, Mapping):
            continue
        if (habit_id is not None and str(habit.get("id")) == str(habit_id)) or str(habit.get("name", "")).strip() == name.strip():
            return ProbeResult(True, {"id": str(habit.get("id")), "name": habit.get("name")}, "DayMind 习惯回查一致")
    return ProbeResult(False, {"id": str(habit_id), "name": name}, "回查失败：习惯不存在")


async def probe_daymind_habit_checked(habit: str, date: str, checked: bool) -> ProbeResult:
    from app.tools.daymind_tools import _request

    habits = await _request("GET", "/api/habits") or []
    for item in habits if isinstance(habits, list) else []:
        if not isinstance(item, Mapping):
            continue
        if str(item.get("name", "")).strip().lower() != habit.strip().lower():
            continue
        actual = date in (item.get("checks") or [])
        evidence = {"habit": item.get("name"), "date": date, "checked": actual}
        if actual != checked:
            return ProbeResult(False, evidence, f"回查打卡状态不一致（{actual} != {checked}）")
        return ProbeResult(True, evidence, "DayMind 打卡回查一致")
    return ProbeResult(False, {"habit": habit, "date": date}, "回查失败：习惯不存在")