"""本文件用途
------------
H4-01：**只读工具结果缓存**（进程内 LRU + TTL，默认关闭）。

为什么需要
----------
同一轮任务里，模型经常用**完全相同的参数**重复调用只读工具（同一文件读两遍、
同一关键词搜两次）。这类重复调用没有副作用，但会重复付 I/O / 网络 / 解析成本。
本模块只在「可证明只读」的工具上做结果复用，其余一律不碰。

安全边界（硬约束）
------------------
1. **只缓存显式白名单 ∩ 工具 spec 只读标记**：
   :data:`CACHEABLE_TOOLS` 是显式白名单，且必须同时满足
   ``default_retry_spec(tool).side_effect is SideEffect.NONE``。
   **不得靠工具名猜**（``mcp__*``、exec、delegate、写操作永远不缓存）。
2. **键含租户**：``(user_id, agent_id, model, tool, canonical_args_hash)``；
   跨租户不共享，参数哈希复用 ``app.jobs.client.canonical_args_hash`` 的同一口径
   （键排序 + 紧凑分隔符 + 不转义中文），不含时间戳/随机数。
3. **默认关闭**：``VERBOT_TOOL_RESULT_CACHE_ENABLED`` 未置 true 时
   :func:`get_tool_cache` 的 ``lookup`` 恒返回 ``None``、``store`` 空操作，
   行为与接线前完全一致（上线即脏数据的风险为 0）。
4. **只缓存成功结果**：``ok != True`` 一律不写缓存；超大结果按 ``bypass`` 计数不缓存。
5. **不改变可观测性口径**：命中/未命中/旁路计数通过内部接口上报到 Java 的
   Micrometer registry（``verbot_tool_cache_lookups{result=hit|miss|bypass}``），
   上报失败只 WARN，不影响工具结果。

配置（env；``app/core/config.py`` 属他人独占文件，故在此直读 env）
------------------------------------------------------------------
- ``VERBOT_TOOL_RESULT_CACHE_ENABLED``：默认 false
- ``VERBOT_TOOL_RESULT_CACHE_TTL_SECONDS``：默认 60
- ``VERBOT_TOOL_RESULT_CACHE_MAX_ENTRIES``：默认 256
- ``VERBOT_TOOL_RESULT_CACHE_MAX_ENTRY_BYTES``：默认 65536（单条结果上限，超出不缓存）
- ``VERBOT_TOOL_CACHE_METRICS_FLUSH_SECONDS``：默认 30（指标上报最小间隔）
- ``VERBOT_TOOL_CACHE_METRICS_MIN_EVENTS``：默认 10（攒够多少事件再上报）
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

from app.core.config import settings
from app.jobs.client import canonical_args_hash
from app.tools.base import ToolResult
from app.tools.retry_policy import READ_ONLY_TOOLS, SideEffect, ToolRetrySpec, default_retry_spec

logger = logging.getLogger(__name__)

__all__ = [
    "CACHEABLE_TOOLS",
    "CacheKey",
    "ToolCacheSettings",
    "ToolResultCache",
    "cache_enabled",
    "get_tool_cache",
    "is_cacheable",
    "reset_tool_cache_for_tests",
    "whitelist_violations",
]

#: 可缓存工具（**显式白名单**，必须是 :data:`READ_ONLY_TOOLS` 的子集）。
#:
#: 刻意排除的只读工具：
#: - ``system_monitor``：CPU/内存/磁盘每次都在变，缓存等于返回错数据（且本身极便宜）；
#: - ``daymind_query_schedule`` / ``daymind_due_reminders``：结果随时间漂移，TTL 内也可能失真。
CACHEABLE_TOOLS: frozenset[str] = frozenset(
    {
        "file_search",
        "file_read",
        "office_read",
        "web_search",
        "web_scrape",
        "kwey_search",
        "kwey_read",
    }
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def cache_enabled() -> bool:
    """缓存总开关（默认 false）。"""
    return _env_bool("VERBOT_TOOL_RESULT_CACHE_ENABLED", False)


@dataclass(frozen=True)
class ToolCacheSettings:
    """缓存运行参数快照（构造后可测试，不依赖 env）。"""

    enabled: bool = False
    ttl_seconds: float = 60.0
    max_entries: int = 256
    max_entry_bytes: int = 65536
    metrics_flush_seconds: float = 30.0
    metrics_min_events: int = 10

    @classmethod
    def from_env(cls) -> "ToolCacheSettings":
        return cls(
            enabled=cache_enabled(),
            ttl_seconds=_env_float("VERBOT_TOOL_RESULT_CACHE_TTL_SECONDS", 60.0, minimum=0.0),
            max_entries=_env_int("VERBOT_TOOL_RESULT_CACHE_MAX_ENTRIES", 256, minimum=1),
            max_entry_bytes=_env_int(
                "VERBOT_TOOL_RESULT_CACHE_MAX_ENTRY_BYTES", 65536, minimum=1
            ),
            metrics_flush_seconds=_env_float(
                "VERBOT_TOOL_CACHE_METRICS_FLUSH_SECONDS", 30.0, minimum=1.0
            ),
            metrics_min_events=_env_int("VERBOT_TOOL_CACHE_METRICS_MIN_EVENTS", 10, minimum=1),
        )


def whitelist_violations() -> tuple[str, ...]:
    """白名单里不属于只读集合的工具（应为空；由测试守住）。"""
    return tuple(sorted(CACHEABLE_TOOLS - READ_ONLY_TOOLS))


def is_cacheable(tool: str) -> bool:
    """是否允许缓存：白名单 **且** 工具 spec 标记 ``side_effect=none``。

    两道闸门缺一不可——白名单防「新写的只读工具被默认放行」，spec 防
    「白名单残留了已改成写操作的工具」。任一读取失败都按不可缓存处理（fail-closed）。
    """
    name = str(tool or "").strip()
    if name not in CACHEABLE_TOOLS:
        return False
    try:
        spec: ToolRetrySpec = default_retry_spec(name)
    except Exception as exc:  # noqa: BLE001 - 策略不可用按不可缓存处理
        logger.warning("工具只读标记读取失败（按不可缓存处理）：tool=%s error=%s",
                       name, type(exc).__name__)
        return False
    return spec.side_effect is SideEffect.NONE


@dataclass(frozen=True)
class CacheKey:
    """缓存键：租户 + Agent/模型 + 工具 + 规范化参数哈希（全部为不可变值）。"""

    user_id: int
    agent_id: Optional[int]
    model: str
    tool: str
    args_hash: str


@dataclass
class _Entry:
    expires_at: float
    result: ToolResult


def _copy_result(result: ToolResult) -> Optional[ToolResult]:
    """返回一份深拷贝（缓存内的对象绝不直接交给调用方，防跨调用污染）。"""
    try:
        return result.model_copy(deep=True)
    except Exception as exc:  # noqa: BLE001 - 拷贝失败按不缓存处理
        logger.warning("工具结果深拷贝失败（跳过缓存）：tool=%s error=%s",
                       getattr(result, "tool", ""), type(exc).__name__)
        return None


def _result_size(result: ToolResult) -> int:
    """结果大小估算（字节，序列化长度；只用于容量控制，不追求精确）。"""
    try:
        return len(result.model_dump_json().encode("utf-8"))
    except Exception:  # noqa: BLE001
        return 1 << 62  # 无法度量 → 视为超大，不缓存


class ToolResultCache:
    """进程内 LRU + TTL 缓存（线程安全；不跨进程、不落盘）。"""

    def __init__(
        self,
        settings_snapshot: Optional[ToolCacheSettings] = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings_snapshot or ToolCacheSettings.from_env()
        self._clock = clock
        self._entries: "OrderedDict[CacheKey, _Entry]" = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0
        self._bypasses = 0
        self._on_event: Optional[Callable[[], None]] = None

    # ------------------------------------------------------------------
    # 配置/观测
    # ------------------------------------------------------------------

    @property
    def options(self) -> ToolCacheSettings:
        """当前参数快照（只读；改配置请重建实例）。"""
        return self._settings

    @property
    def enabled(self) -> bool:
        return bool(self._settings.enabled and self._settings.ttl_seconds > 0)

    def set_metrics_hook(self, hook: Optional[Callable[[], None]]) -> None:
        """注册「有事件了」回调（用于节流上报；回调必须自身绝不抛异常）。"""
        self._on_event = hook

    def _bump(self, outcome: str) -> None:
        with self._lock:
            if outcome == "hit":
                self._hits += 1
            elif outcome == "miss":
                self._misses += 1
            else:
                self._bypasses += 1
        self._notify()

    def _notify(self) -> None:
        """通知「有事件了」（用于节流上报）；任何异常都不得打断工具链路。"""
        hook = self._on_event
        if hook is None:
            return
        try:
            hook()
        except Exception as exc:  # noqa: BLE001 - 观测绝不打断工具链路
            logger.warning("缓存指标回调失败（忽略）：%s", type(exc).__name__)

    def pending_metrics(self) -> dict[str, int]:
        with self._lock:
            return {"hit": self._hits, "miss": self._misses, "bypass": self._bypasses}

    def drain_metrics(self) -> dict[str, int]:
        with self._lock:
            drained = {"hit": self._hits, "miss": self._misses, "bypass": self._bypasses}
            self._hits = self._misses = self._bypasses = 0
        return drained

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    # ------------------------------------------------------------------
    # 主路径
    # ------------------------------------------------------------------

    def key_for(
        self,
        *,
        user_id: Optional[int],
        agent_id: Optional[int],
        tool: str,
        args: Mapping[str, Any],
        model: Optional[str] = None,
    ) -> Optional[CacheKey]:
        """构造缓存键；不可缓存/不可归属时返回 ``None``（并记 bypass）。"""
        if not self.enabled:
            return None
        if not is_cacheable(tool):
            self._bump("bypass")
            return None
        # 租户缺失（0/None）= 无法保证隔离，宁可不缓存
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            self._bump("bypass")
            return None
        try:
            args_hash = canonical_args_hash(dict(args or {}))
        except Exception as exc:  # noqa: BLE001 - 参数不可规范化按不缓存处理
            logger.warning("工具参数规范化失败（跳过缓存）：tool=%s error=%s",
                           tool, type(exc).__name__)
            self._bump("bypass")
            return None
        model_name = model
        if model_name is None:
            model_name = str(getattr(settings, "bailian_model", "") or "")
        return CacheKey(
            user_id=int(user_id),
            agent_id=agent_id if isinstance(agent_id, int) else None,
            model=str(model_name),
            tool=str(tool),
            args_hash=args_hash,
        )

    def lookup(self, key: Optional[CacheKey]) -> Optional[ToolResult]:
        """命中返回结果副本；未命中/过期返回 ``None``。"""
        if not self.enabled or key is None:
            return None
        cached: Optional[ToolResult] = None
        outcome = "miss"
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
            elif entry.expires_at <= self._clock():
                self._entries.pop(key, None)
                self._misses += 1
            else:
                self._entries.move_to_end(key)
                cached = entry.result
                outcome = "hit"
        if outcome != "hit":
            self._notify()
            return None
        copied = _copy_result(cached)
        if copied is None:
            # 拷贝失败不能算命中（调用方会重新执行），计 bypass 而不是 hit。
            with self._lock:
                self._bypasses += 1
            self._notify()
            return None
        with self._lock:
            self._hits += 1
        self._notify()
        # 命中不是一次真实执行：把耗时归零，避免把「上次执行耗时」记到这次调用头上。
        try:
            copied.elapsed_ms = 0
        except Exception:  # noqa: BLE001 - 字段不可写时保持原样（不影响结果本身）
            pass
        return copied

    def store(self, key: Optional[CacheKey], result: Optional[ToolResult]) -> None:
        """写入成功结果；非成功/超大/拷贝失败一律不写（超大按 bypass 计数）。"""
        if not self.enabled or key is None or result is None:
            return
        if not bool(getattr(result, "ok", False)):
            return
        if _result_size(result) > self._settings.max_entry_bytes:
            self._bump("bypass")
            return
        copied = _copy_result(result)
        if copied is None:
            self._bump("bypass")
            return
        expires_at = self._clock() + float(self._settings.ttl_seconds)
        with self._lock:
            self._entries[key] = _Entry(expires_at=expires_at, result=copied)
            self._entries.move_to_end(key)
            overflow = len(self._entries) - int(self._settings.max_entries)
            for _ in range(max(0, overflow)):
                self._entries.popitem(last=False)


class ToolCacheMetricsReporter:
    """把 hit/miss/bypass 增量异步上报到 Java（H2-02 的 Micrometer registry）。

    - **不阻塞工具链路**：只在有运行中事件循环时 ``create_task``，失败只 WARN；
    - **节流**：攒够 ``metrics_min_events`` 或距上次上报超过 ``metrics_flush_seconds``；
    - **不重试**：指标丢一批不影响正确性（下次 drain 会包含新事件）。
    """

    PATH = "/api/v1/internal/tool-cache/metrics"

    def __init__(self, cache: ToolResultCache, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._cache = cache
        self._clock = clock
        self._last_flush = clock()
        self._inflight = False
        # 强引用未完成的 task（asyncio 只持弱引用，否则任务可能在执行中被 GC 掉）
        self._tasks: "set[asyncio.Task[None]]" = set()
        cache.set_metrics_hook(self.on_event)

    def on_event(self) -> None:
        pending = self._cache.pending_metrics()
        total = sum(pending.values())
        if total <= 0:
            return
        interval_ok = (self._clock() - self._last_flush) >= self._cache.options.metrics_flush_seconds
        if total < self._cache.options.metrics_min_events and not interval_ok:
            return
        if self._inflight:
            return
        deltas = self._cache.drain_metrics()
        if sum(deltas.values()) <= 0:
            return
        self._last_flush = self._clock()
        self._spawn(deltas)

    def _spawn(self, deltas: Mapping[str, int]) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # 同步上下文（例如单测直接调 cache）：不擅自建 loop，丢弃本批
            return
        self._inflight = True
        try:
            task = loop.create_task(self._post(dict(deltas)))
        except Exception as exc:  # noqa: BLE001 - 建任务失败不能让 _inflight 永久卡住
            self._inflight = False
            logger.warning("工具缓存指标上报任务创建失败（忽略）：%s", type(exc).__name__)
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _post(self, deltas: Mapping[str, int]) -> None:
        try:
            key = _internal_key()
            if not key:
                logger.warning("工具缓存指标未上报：未配置 VERBOT_INTERNAL_KEY")
                return
            from app.core.http import internal_async_client  # noqa: WPS433

            base = str(getattr(settings, "java_api_base_url", "") or "").rstrip("/")
            if not base:
                return
            async with internal_async_client(timeout=2.0) as client:
                response = await client.post(
                    base + self.PATH,
                    json={
                        "hits": int(deltas.get("hit", 0)),
                        "misses": int(deltas.get("miss", 0)),
                        "bypasses": int(deltas.get("bypass", 0)),
                    },
                    headers={"X-Internal-Key": key},
                )
            if response.status_code >= 400:
                logger.warning(
                    "工具缓存指标上报被拒：http=%s", response.status_code
                )
        except Exception as exc:  # noqa: BLE001 - 观测失败不影响工具
            logger.warning("工具缓存指标上报失败（忽略）：%s", type(exc).__name__)
        finally:
            self._inflight = False


def _internal_key() -> str:
    """取任务域内部密钥（/api/v1/internal/**；域密钥未配置时回退主密钥）。"""
    try:
        if hasattr(settings, "require_internal_task_key"):
            return str(settings.require_internal_task_key() or "").strip()
    except Exception:  # noqa: BLE001
        return ""
    raw = getattr(settings, "internal_key", None)
    if raw is None:
        return ""
    getter = getattr(raw, "get_secret_value", None)
    if callable(getter):
        try:
            return str(getter() or "").strip()
        except Exception:  # noqa: BLE001
            return ""
    return str(raw).strip()


# ---------------------------------------------------------------------------
# 进程内单例（生产用；测试请自建 ToolResultCache 实例）
# ---------------------------------------------------------------------------

_CACHE: Optional[ToolResultCache] = None

_REPORTER: Optional[ToolCacheMetricsReporter] = None

_CACHE_LOCK = threading.Lock()


def get_tool_cache() -> ToolResultCache:
    """取进程内缓存单例（首次调用读 env；关闭时所有操作是 no-op）。"""
    global _CACHE, _REPORTER
    if _CACHE is not None:
        return _CACHE
    with _CACHE_LOCK:
        if _CACHE is None:
            snapshot = ToolCacheSettings.from_env()
            _CACHE = ToolResultCache(snapshot)
            if snapshot.enabled:
                _REPORTER = ToolCacheMetricsReporter(_CACHE)
                logger.info(
                    "工具结果缓存已启用：ttl=%.0fs max_entries=%d max_entry_bytes=%d",
                    snapshot.ttl_seconds,
                    snapshot.max_entries,
                    snapshot.max_entry_bytes,
                )
    return _CACHE


def reset_tool_cache_for_tests() -> None:
    """测试用：重置单例（生产路径不调用）。"""
    global _CACHE, _REPORTER
    with _CACHE_LOCK:
        _CACHE = None
        _REPORTER = None
