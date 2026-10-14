"""本文件用途
------------
最小通信守卫：为通信中心提供三道防线 ——
**去重缓存**（同请求复用）、**预算硬兜底**（深度/次数/token，第一层）、
**分层循环检测**（预算兜底 + 调用链图，第二层）。

依据契约
--------
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-D
  - 【已知陷阱】③「循环检测第一层必须预算硬兜底（深度/次数先于图检测）」；
  - 【动作】④「最小守卫：去重缓存、单任务请求/深度预算、分层循环检测（预算兜底 + 调用链图）」；
  - 【验收】「无目的/重复/越权/超预算被拦截或复用；直接与间接循环在预算耗尽前终止」。
- ``app/core/comm/message.py``：``dedup_key`` = SHA-256（CHAR(64)）。

主要责任模块
------------
``app/core/comm/hub.py`` 在第 3 步（去重/复用）与「规则放行前」调用本守卫。

运行说明
--------
默认使用**进程内内存**去重缓存与预算计数（``DedupCache``），
无需 Redis / MySQL —— 满足 M1「MySQL 未运行」环境下可测可跑。
（若后续改用 Redis 承载，需按 M1-D【上报条件】在 ADR §6 补录 ``comm:req:*`` 键。）
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Literal, Optional, Sequence

from app.core.comm.message import DEFAULT_TOKEN_BUDGET


@dataclass(frozen=True)
class GuardLimits:
    """守卫预算上限（单任务维度）。"""

    max_depth: int = 5
    max_requests_per_task: int = 20
    max_response_tokens: int = 4096
    dedup_ttl_seconds: float = 300.0


@dataclass(frozen=True)
class GuardDecision:
    """守卫判定结果。"""

    allowed: bool
    action: Literal["allow", "block"]
    reason: str = ""


class DedupCache:
    """进程内 TTL 去重缓存（键 → 既有响应载荷）。

    ``time_source`` 可注入（测试用假时钟），默认 ``time.monotonic``。
    """

    def __init__(
        self,
        ttl_seconds: float = 300.0,
        *,
        time_source: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = max(0.0, float(ttl_seconds))
        self._now = time_source
        self._store: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        entry = self._store.get(key)
        if entry is None:
            return None
        stamp, value = entry
        if self._ttl > 0 and (self._now() - stamp) > self._ttl:
            self._store.pop(key, None)
            return None
        return value

    def put(self, key: str, value: Any) -> None:
        self._store[key] = (self._now(), value)

    def clear(self) -> None:
        self._store.clear()


def creates_cycle(edges: Sequence[tuple[int, int]], new_edge: tuple[int, int]) -> bool:
    """调用链图上追加 ``new_edge`` 是否成环（自环或间接环）。

    原理：在已有向图 ``edges`` 上加入 ``(u, v)`` 会成环 ⇔ ``u == v``
    或 ``u`` 从 ``v`` 可达。
    """
    u, v = new_edge
    if u == v:
        return True
    adjacency: dict[int, set[int]] = {}
    for a, b in edges:
        adjacency.setdefault(a, set()).add(b)
    stack = [v]
    seen: set[int] = set()
    while stack:
        node = stack.pop()
        if node == u:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(adjacency.get(node, ()))
    return False


class CommGuard:
    """最小通信守卫：去重缓存 + 预算硬兜底 + 分层循环检测。"""

    def __init__(
        self,
        *,
        limits: Optional[GuardLimits] = None,
        dedup_cache: Optional[DedupCache] = None,
    ) -> None:
        self._limits = limits or GuardLimits()
        self._dedup = dedup_cache or DedupCache(self._limits.dedup_ttl_seconds)
        self._request_counts: dict[int, int] = {}
        self._edges: dict[int, list[tuple[int, int]]] = {}

    @property
    def limits(self) -> GuardLimits:
        return self._limits

    # ---------------- 去重 / 复用 ----------------

    def find_reuse(self, dedup_key: str) -> Optional[Any]:
        """命中则返回既有响应载荷，否则 ``None``。"""
        return self._dedup.get(dedup_key)

    def remember(self, dedup_key: str, payload: Any) -> None:
        """记录请求对应的响应载荷，供后续同键请求复用。"""
        self._dedup.put(dedup_key, payload)

    # ---------------- 预算硬兜底 + 分层循环检测 ----------------

    def precheck(
        self,
        *,
        task_id: Optional[int],
        chain: Sequence[int],
        sender_agent_id: int,
        recipient_agent_id: Optional[int],
        token_budget: Optional[int] = None,
    ) -> GuardDecision:
        """转发前判定：第一层预算硬兜底，第二层调用链图循环检测。

        Args:
            task_id: 关联任务（``None`` 时仅做与任务无关的深度/环检测）。
            chain: 当前调用链路径（祖先后代有序的 Agent ID 序列，含发起方）。
            sender_agent_id: 本次发送方。
            recipient_agent_id: 本次接收方（``None`` 视为广播，跳过环检测）。
            token_budget: 单次响应 token 预算（超过硬上限即拦截）。
        """
        # 第一层：预算硬兜底（必须先于图检测）
        depth = len(chain)
        if depth + 1 > self._limits.max_depth:
            return GuardDecision(
                False, "block",
                f"预算硬兜底：调用深度超限（{depth + 1}>{self._limits.max_depth}）",
            )
        if task_id is not None:
            used = self._request_counts.get(task_id, 0)
            if used + 1 > self._limits.max_requests_per_task:
                return GuardDecision(
                    False, "block",
                    f"预算硬兜底：单任务请求数超限（{used + 1}>{self._limits.max_requests_per_task}）",
                )
        effective_budget = token_budget if token_budget is not None else DEFAULT_TOKEN_BUDGET
        if effective_budget > self._limits.max_response_tokens:
            return GuardDecision(
                False, "block",
                f"预算硬兜底：响应 token 预算超限（{effective_budget}>{self._limits.max_response_tokens}）",
            )

        # 第二层：调用链图循环检测（直接自环 + 间接环）
        if recipient_agent_id is None:
            return GuardDecision(True, "allow", "")
        edges = self._edges.get(task_id, []) if task_id is not None else []
        if creates_cycle(edges, (sender_agent_id, recipient_agent_id)):
            return GuardDecision(
                False, "block",
                f"循环检测：请求链成环（{sender_agent_id}→{recipient_agent_id}）",
            )
        return GuardDecision(True, "allow", "")

    def commit(
        self,
        *,
        task_id: Optional[int],
        sender_agent_id: int,
        recipient_agent_id: Optional[int],
    ) -> None:
        """放行后登记：累计单任务请求数、记录调用链边。"""
        if task_id is not None:
            self._request_counts[task_id] = self._request_counts.get(task_id, 0) + 1
            if recipient_agent_id is not None:
                self._edges.setdefault(task_id, []).append(
                    (sender_agent_id, recipient_agent_id)
                )

    def reset_task(self, task_id: int) -> None:
        """清除某任务的预算与调用链状态（任务结束时调用）。"""
        self._request_counts.pop(task_id, None)
        self._edges.pop(task_id, None)


__all__ = [
    "CommGuard",
    "DedupCache",
    "GuardDecision",
    "GuardLimits",
    "creates_cycle",
]