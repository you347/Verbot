"""本文件用途
------------
P1 系统监控工具执行层：``system_monitor``（psutil 只读）。

依据契约
--------
- ``doc/电子规划/p1/P1落地设计.md`` §4.4（system_monitor 规格）
- ``doc/架构决策记录.md`` D36（P1 六个工具之一）
- 安全约束：``process`` 明细**不得包含其他用户的进程命令行**（可能含密钥），
  只返回进程名与 PID。
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import psutil

from app.schemas.common import ApiError, ErrorCode
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

logger = logging.getLogger(__name__)

_VALID_METRICS = frozenset({"cpu", "memory", "disk", "process", "all"})


def _disk_anchor() -> str:
    if os.name == "nt":
        return os.environ.get("SystemDrive", "C:") + "\\"
    return "/"


async def system_monitor(metric: str = "all", *, agent_id: int | None = None) -> ToolResult:
    """读取本机 CPU / 内存 / 磁盘 / 进程状态（只读，无副作用）。"""
    start = time.perf_counter()
    assert_tool_invokable("system_monitor")
    enforce_rate_limit(agent_id)

    if metric not in _VALID_METRICS:
        raise ApiError(ErrorCode.PARAM_INVALID, f"未知的 metric：{metric}", http_status=400)

    data: dict[str, Any] = {}
    data["cpu_percent"] = psutil.cpu_percent(interval=None)

    memory = psutil.virtual_memory()
    data["memory_total"] = memory.total
    data["memory_used"] = memory.used
    data["memory_percent"] = memory.percent

    disk = psutil.disk_usage(_disk_anchor())
    data["disk_total"] = disk.total
    data["disk_used"] = disk.used

    data["process_count"] = len(psutil.pids())

    if metric in ("process", "all"):
        processes: list[dict[str, Any]] = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                processes.append({"pid": proc.info.get("pid"), "name": proc.info.get("name")})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        # 只含 name / pid，绝不含 cmdline（可能含密钥）
        data["processes"] = processes

    return ToolResult(
        tool="system_monitor",
        ok=True,
        data=data,
        message="系统状态读取完成",
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


__all__ = ["system_monitor"]