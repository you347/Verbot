"""本文件用途
------------
L1 维度 6：按 Agent 分桶的工具调用频率限制（每 Agent 每分钟 ≤ ``tool_rate_limit_per_min``）。

依据契约
--------
- ``doc/安全沙箱设计.md`` §三 维度 6：每 Agent 每分钟 ≤ **60** 次，超限 429。
- ``doc/电子规划/p1/P1落地设计.md`` §9.2：限流复用冻结码 ``TOO_MANY_REQUESTS``(42901) + HTTP 429。
- ``doc/电子规划/p1/P1落地设计.md`` §4.5：``web_search`` 虽出站目标是固定百炼域名，但仍计入限流。

设计说明与限制
--------------
1. **分桶键 = agent_id**，不是全局计数（卡内已知陷阱第 6 条）。
2. **固定分钟窗口**（floor(now / 60)）：实现简单；已知边界突发问题——
   窗口切换瞬间可能有最多 2× 的瞬时突发（前窗末尾 + 新窗开头）。
   如需严格平滑，P2 换滑动窗口 / 令牌桶。
3. ⚠️ **本实现为进程内内存计数**：在多 worker（如 uvicorn ``--workers N``）部署下，
   各 worker 各有一份计数，实际放行量会随 worker 数放大，**不准确**。
   Redis 版分布式计数属 **P2**。
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from app.core.config import settings
from app.schemas.common import RateLimitedError

#: 固定窗口长度（秒）
WINDOW_SECONDS = 60

_lock = threading.Lock()
#: agent_id -> (window_index, count_in_window)
_buckets: dict[int, tuple[int, int]] = {}


def check_rate_limit(
    agent_id: int,
    *,
    limit: Optional[int] = None,
    now: Optional[float] = None,
) -> None:
    """记一次工具调用并校验是否超限。

    Args:
        agent_id: Agent 主键，作为分桶键。
        limit: 覆盖默认阈值（次/分钟）；默认取 ``settings.tool_rate_limit_per_min``。
        now: 覆盖当前时间戳（秒），仅供单测注入。

    Raises:
        RateLimitedError: 同一 Agent 在当前分钟窗口内的调用计数超过阈值（42901 / 429）。
    """
    cap = settings.tool_rate_limit_per_min if limit is None else limit
    timestamp = time.time() if now is None else now
    window = int(timestamp // WINDOW_SECONDS)

    with _lock:
        current_window, count = _buckets.get(agent_id, (window, 0))
        if current_window != window:
            current_window, count = window, 0
        count += 1
        _buckets[agent_id] = (current_window, count)

    if count > cap:
        # TODO(P2)：多 worker 下本进程内计数不准，改 Redis 分布式计数。
        raise RateLimitedError(f"请求过于频繁：单 Agent 每分钟最多 {cap} 次工具调用")


def reset_rate_limit_state() -> None:
    """清空进程内限流计数（仅供单测使用，勿在业务代码中调用）。"""
    with _lock:
        _buckets.clear()


__all__ = ["WINDOW_SECONDS", "check_rate_limit", "reset_rate_limit_state"]