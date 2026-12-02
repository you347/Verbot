"""H4-01 soak / 上线验证：只读工具结果缓存。

与 ``test_tool_cache.py``（单测红线）互补，本文件只做**规模化不变量**验证：
用假时钟 + 纯内存 ``ToolResultCache`` 跑 ≥10k 次 lookup/store，不连 Redis/MySQL/Chroma，
不依赖真实 LLM/Java/网络。

覆盖的不变量
------------
1. 命中率与容量：热点复用命中率符合预期，``len(cache)`` 任何时刻 ≤ ``max_entries``；
2. TTL：到期（含边界时刻）一律 miss 并清出，跨批次存储互不影响；
3. 默认关闭 / 禁用：零缓存、零事件、全部走真实执行（wiring 级验证）；
4. 隔离：租户 / Agent / 模型 / 参数哈希任一维度不同即不同键，命中值不串；
5. 白名单外与副作用工具（写 / exec / delegate / MCP / 未登记）：永不缓存、恒 bypass；
6. 失败结果（``ok=False``）不缓存；超大 / 不可序列化结果 bypass 且不占用容量；
7. 指标守恒：每次 lookup 恰好落 hit/miss/bypass 之一，drain 后归零；
8. 并发：多线程共享实例下无异常、无脏读、容量与计数守恒；
9. 观测回调抛异常不得打断缓存/工具链路。
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Optional

import pytest

from app.core import tool_cache as cache_module
from app.core.tool_cache import (
    CACHEABLE_TOOLS,
    CacheKey,
    ToolCacheSettings,
    ToolResultCache,
    is_cacheable,
    reset_tool_cache_for_tests,
)
from app.tools.base import ToolResult
from app.tools.retry_policy import SideEffect, ToolRetrySpec

# soak 规模（每项都远超卡面要求的 10k 次 lookup/store）
SOAK_HOT_ROUNDS = 12_000
SOAK_COLD_KEYS = 600
SOAK_HOT_KEYS = 32
SOAK_UNIQUE_STORES = 10_000
SOAK_TENANT_COMBOS = 2_000
SOAK_TOOL_ROUNDS = 1_000
SOAK_FAILED_ROUNDS = 5_000
SOAK_THREADS = 8
SOAK_THREAD_OPS = 1_500
SOAK_HOOK_OPS = 3_000

#: 白名单外 + 有副作用 + 只读但刻意不缓存 的工具（逐一确认永不缓存）
NON_CACHEABLE_TOOLS = (
    "file_write",
    "office_docx_write",
    "shell_exec",
    "code_exec",
    "delegate",
    "mcp__fs__write_file",
    "mcp__fs__read_file",  # MCP 无法证明只读 → 不缓存（即使名字像读）
    "system_monitor",  # 只读但每次都在变
    "daymind_due_reminders",  # 结果随时间漂移
    "unknown_tool",
)


class FakeClock:
    """可推进的单调假时钟（不 sleep、不受机器负载影响）。"""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = float(now)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


def _settings(**overrides: Any) -> ToolCacheSettings:
    base: dict[str, Any] = dict(
        enabled=True,
        ttl_seconds=3600.0,
        max_entries=256,
        max_entry_bytes=4096,
        metrics_flush_seconds=3600.0,
        metrics_min_events=1_000_000,
    )
    base.update(overrides)
    return ToolCacheSettings(**base)


def _ok(tag: str, *, tool: str = "file_read", pad: int = 32) -> ToolResult:
    return ToolResult(tool=tool, ok=True, data={"tag": tag, "content": "x" * pad})


def _key(
    cache: ToolResultCache,
    *,
    user_id: int = 1,
    agent_id: Optional[int] = 1,
    tool: str = "file_read",
    args: Optional[dict[str, Any]] = None,
    model: Optional[str] = "m1",
) -> CacheKey:
    key = cache.key_for(
        user_id=user_id, agent_id=agent_id, tool=tool, args=args or {"path": "/a"}, model=model
    )
    assert key is not None, "合法租户 + 白名单只读工具必须能生成缓存键"
    return key


# ---------------------------------------------------------------------------
# 1. 命中率 / 容量 / 指标守恒（12,600 lookup + 632 store）
# ---------------------------------------------------------------------------


def test_soak_hit_ratio_capacity_and_metric_conservation() -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=256), clock=clock)
    lookups = stores = 0
    peak = 0

    # A. 冷启动：600 个不同参数全部 miss 并写入 → 容量必须裁到 256
    for i in range(SOAK_COLD_KEYS):
        key = _key(cache, user_id=1 + (i % 3), args={"path": f"/cold/{i}"})
        lookups += 1
        assert cache.lookup(key) is None
        cache.store(key, _ok(f"cold-{i}"))
        stores += 1
        peak = max(peak, len(cache))

    assert cache.pending_metrics()["hit"] == 0
    assert len(cache) == 256, "600 个唯一键必须被 LRU 裁到 max_entries=256"
    assert peak <= 256

    # B. 热点：32 个键轮流 12,000 轮 → 只有首轮 32 次 miss，其余全 hit
    hot = [_key(cache, user_id=1, args={"path": f"/hot/{j}"}) for j in range(SOAK_HOT_KEYS)]
    hits = 0
    for round_no in range(SOAK_HOT_ROUNDS):
        j = round_no % SOAK_HOT_KEYS
        key = hot[j]
        lookups += 1
        got = cache.lookup(key)
        if got is not None:
            hits += 1
            # 命中值必须与键一一对应（防跨键/跨维度串数据）
            assert got.data["tag"] == f"hot-{j}"
        else:
            assert round_no < SOAK_HOT_KEYS, "首轮之后不应再出现热点键 miss"
            cache.store(key, _ok(f"hot-{j}"))
            stores += 1
        peak = max(peak, len(cache))

    metrics = cache.pending_metrics()
    assert metrics["hit"] == SOAK_HOT_ROUNDS - SOAK_HOT_KEYS == 11_968
    assert metrics["miss"] == SOAK_COLD_KEYS + SOAK_HOT_KEYS == 632
    assert metrics["bypass"] == 0
    # 指标守恒：每次 lookup 恰好一个结果标签
    assert sum(metrics.values()) == lookups == 12_600
    assert lookups + stores == 13_232 >= 10_000
    assert peak <= 256 and len(cache) == 256
    assert metrics["hit"] / lookups >= 0.90

    # drain 归零，不重复计数
    drained = cache.drain_metrics()
    assert drained == metrics
    assert cache.pending_metrics() == {"hit": 0, "miss": 0, "bypass": 0}


# ---------------------------------------------------------------------------
# 2. 容量上限：10,000 个唯一键
# ---------------------------------------------------------------------------


def test_soak_ten_thousand_unique_stores_never_exceed_capacity() -> None:
    clock = FakeClock()
    max_entries = 64
    cache = ToolResultCache(_settings(max_entries=max_entries), clock=clock)
    peak = 0
    keys: list[CacheKey] = []
    for i in range(SOAK_UNIQUE_STORES):
        key = _key(cache, user_id=1, args={"path": f"/uniq/{i}"})
        keys.append(key)
        cache.store(key, _ok(f"uniq-{i}", pad=8))
        if i % 500 == 0:
            peak = max(peak, len(cache))

    assert peak <= max_entries
    assert len(cache) == max_entries, "10,000 次唯一写入后应恰好保留最近 64 条"

    # 最近写入的条目可命中，最早的必然已被淘汰
    newest = cache.lookup(keys[-1])
    assert newest is not None and newest.data["tag"] == f"uniq-{SOAK_UNIQUE_STORES - 1}"
    assert cache.lookup(keys[0]) is None
    metrics = cache.pending_metrics()
    assert metrics == {"hit": 1, "miss": 1, "bypass": 0}


# ---------------------------------------------------------------------------
# 3. TTL：跨批次过期（含边界）
# ---------------------------------------------------------------------------


def test_soak_ttl_expiry_across_batches_and_boundary() -> None:
    clock = FakeClock()
    ttl = 30.0
    cache = ToolResultCache(_settings(ttl_seconds=ttl, max_entries=4096), clock=clock)

    batch_a = [_key(cache, user_id=1, args={"path": f"/a/{i}"}) for i in range(2000)]
    for i, key in enumerate(batch_a):
        cache.store(key, _ok(f"a-{i}"))
    clock.advance(15.0)
    batch_b = [_key(cache, user_id=2, args={"path": f"/b/{i}"}) for i in range(1000)]
    for i, key in enumerate(batch_b):
        cache.store(key, _ok(f"b-{i}"))

    # t0+29.9：两批都新鲜
    clock.advance(14.9)
    hits = sum(1 for key in batch_a if cache.lookup(key) is not None)
    hits += sum(1 for key in batch_b if cache.lookup(key) is not None)
    assert hits == 3000
    assert len(cache) == 3000

    # t0+30.1：A 批过期，B 批仍新鲜
    clock.advance(0.2)
    expired = sum(1 for key in batch_a if cache.lookup(key) is None)
    alive = sum(1 for key in batch_b if cache.lookup(key) is not None)
    assert expired == 2000, "超过 TTL 的键必须全部 miss"
    assert alive == 1000
    assert len(cache) == 1000, "过期条目被查询清出后容量必须回落"

    # 边界：恰好等于 TTL 即视为过期（expires_at <= now）
    boundary_key = _key(cache, user_id=3, args={"path": "/boundary"})
    cache.store(boundary_key, _ok("boundary"))
    clock.advance(ttl)
    assert cache.lookup(boundary_key) is None, "年龄恰好等于 TTL 的条目必须过期"
    assert all(cache.lookup(key) is None for key in batch_b)
    assert len(cache) == 0, "全部过期并清出后不得残留条目"


# ---------------------------------------------------------------------------
# 4. 禁用：零缓存、零事件、零容量（10,000 次操作）
# ---------------------------------------------------------------------------


def test_soak_disabled_cache_never_caches_and_never_counts() -> None:
    for overrides in ({"enabled": False}, {"enabled": True, "ttl_seconds": 0.0}):
        clock = FakeClock()
        cache = ToolResultCache(_settings(max_entries=8, **overrides), clock=clock)
        assert cache.enabled is False
        for i in range(SOAK_UNIQUE_STORES):
            key = cache.key_for(
                user_id=1, agent_id=1, tool="file_read", args={"path": f"/d/{i}"}, model="m1"
            )
            assert key is None
            assert cache.lookup(key) is None
            cache.store(key, _ok(f"d-{i}"))
        assert len(cache) == 0
        assert cache.pending_metrics() == {"hit": 0, "miss": 0, "bypass": 0}


def test_default_env_flag_off_means_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VERBOT_TOOL_RESULT_CACHE_ENABLED", raising=False)
    reset_tool_cache_for_tests()
    try:
        assert cache_module.cache_enabled() is False
        assert ToolCacheSettings.from_env().enabled is False
        cache = cache_module.get_tool_cache()
        assert cache.enabled is False
    finally:
        reset_tool_cache_for_tests()


# ---------------------------------------------------------------------------
# 5. 隔离：租户 / Agent / 模型 / 参数哈希
# ---------------------------------------------------------------------------


def test_soak_tenant_agent_model_and_args_isolation() -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=4096), clock=clock)
    keys: dict[tuple[int, int, str, int], CacheKey] = {}
    for user_id in range(1, 6):
        for agent_id in range(1, 5):
            for model in ("m1", "m2"):
                for idx in range(50):
                    key = _key(
                        cache,
                        user_id=user_id,
                        agent_id=agent_id,
                        model=model,
                        args={"path": f"/iso/{idx}"},
                    )
                    keys[(user_id, agent_id, model, idx)] = key
                    cache.store(key, _ok(f"u{user_id}-a{agent_id}-{model}-{idx}"))
    assert len(keys) == SOAK_TENANT_COMBOS == 2000
    assert len(set(keys.values())) == SOAK_TENANT_COMBOS, "任一维度不同必须是不同键"
    assert len(cache) == SOAK_TENANT_COMBOS

    hits = 0
    for (user_id, agent_id, model, idx), key in keys.items():
        got = cache.lookup(key)
        assert got is not None
        assert got.data["tag"] == f"u{user_id}-a{agent_id}-{model}-{idx}"
        hits += 1
    assert hits == SOAK_TENANT_COMBOS

    # 跨租户负例：参数完全相同，仅换租户 → 必须 miss（200 次）
    for i in range(200):
        other = _key(cache, user_id=999, agent_id=1, model="m1", args={"path": f"/iso/{i % 50}"})
        assert cache.lookup(other) is None

    # 参数哈希：顺序无关；值不同/多一个字段即换键
    base_args = {"path": "/p", "page": 2, "q": "中文"}
    k1 = _key(cache, user_id=7, args=dict(base_args))
    k2 = _key(cache, user_id=7, args={"q": "中文", "page": 2, "path": "/p"})
    assert k1 == k2
    variants = [
        {"path": "/p", "page": 3, "q": "中文"},
        {"path": "/p", "page": 2},
        {"path": "/p ", "page": 2, "q": "中文"},
        {"path": "/P", "page": 2, "q": "中文"},
    ]
    for variant in variants:
        assert _key(cache, user_id=7, args=variant) != k1

    # 租户缺失/非法（0/None/负数/bool）恒 bypass，不建键
    before = cache.pending_metrics()["bypass"]
    for bad_user in (0, None, -1, True):
        for i in range(250):
            assert (
                cache.key_for(
                    user_id=bad_user,
                    agent_id=1,
                    tool="file_read",
                    args={"path": f"/bad/{i}"},
                    model="m1",
                )
                is None
            )
    assert cache.pending_metrics()["bypass"] - before == 1_000


# ---------------------------------------------------------------------------
# 6. 白名单外 / 副作用工具：永不缓存（10,000 次）
# ---------------------------------------------------------------------------


def test_soak_non_cacheable_tools_never_cached() -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=64), clock=clock)
    calls = 0
    for round_no in range(SOAK_TOOL_ROUNDS):
        for tool in NON_CACHEABLE_TOOLS:
            assert is_cacheable(tool) is False
            key = cache.key_for(
                user_id=1,
                agent_id=1,
                tool=tool,
                args={"path": "/same", "cmd": "ls"},
                model="m1",
            )
            assert key is None
            assert cache.lookup(key) is None
            cache.store(key, _ok("should-not-cache", tool=tool))
            calls += 1
    assert calls == SOAK_TOOL_ROUNDS * len(NON_CACHEABLE_TOOLS) == 10_000
    assert len(cache) == 0
    assert cache.pending_metrics()["hit"] == 0
    assert cache.pending_metrics()["bypass"] == calls

    # 白名单本身必须是只读集合子集，且不含 exec/delegate/MCP
    assert CACHEABLE_TOOLS <= cache_module.READ_ONLY_TOOLS
    assert not any(name.startswith("mcp__") for name in CACHEABLE_TOOLS)
    assert not ({"delegate", "shell_exec", "code_exec", "file_write"} & CACHEABLE_TOOLS)


def test_whitelisted_tool_demoted_by_spec_is_not_cacheable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """白名单残留了已改成非只读的工具 → spec 闸门必须拦下（fail-closed）。"""
    cache = ToolResultCache(_settings(), clock=FakeClock())
    monkeypatch.setattr(
        cache_module,
        "default_retry_spec",
        lambda name: ToolRetrySpec(side_effect=SideEffect.IDEMPOTENT),
    )
    for i in range(1_000):
        assert (
            cache.key_for(
                user_id=1, agent_id=1, tool="file_read", args={"path": f"/x/{i}"}, model="m1"
            )
            is None
        )
    assert cache.pending_metrics()["bypass"] == 1_000

    # spec 读取抛异常 → 同样按不可缓存处理
    def _boom(name: str) -> ToolRetrySpec:
        raise RuntimeError("policy unavailable")

    monkeypatch.setattr(cache_module, "default_retry_spec", _boom)
    assert is_cacheable("file_read") is False


# ---------------------------------------------------------------------------
# 7. 失败结果 / 超大结果
# ---------------------------------------------------------------------------


def test_soak_failed_results_never_cached() -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=256), clock=clock)
    failures = (
        ToolResult(tool="file_read", ok=False, error_code="tool_error", message="boom"),
        ToolResult(tool="file_read", ok=False, error_code="tool_timeout", message="timeout"),
        ToolResult(tool="file_read", ok=False, error_code="blocked", message="denied"),
    )
    for i in range(SOAK_FAILED_ROUNDS):
        key = _key(cache, user_id=1, args={"path": f"/fail/{i % 500}"})
        cache.store(key, failures[i % len(failures)])
        assert cache.lookup(key) is None
    assert len(cache) == 0, "失败结果一律不得写入缓存"
    metrics = cache.pending_metrics()
    assert metrics == {"hit": 0, "miss": SOAK_FAILED_ROUNDS, "bypass": 0}

    # 成功后同一键立即可命中（失败没有污染条目）
    key = _key(cache, user_id=1, args={"path": "/fail/0"})
    cache.store(key, _ok("recovered"))
    assert cache.lookup(key).data["tag"] == "recovered"


def test_soak_oversized_and_unserializable_results_bypass() -> None:
    clock = FakeClock()
    limit = 1024
    cache = ToolResultCache(_settings(max_entry_bytes=limit), clock=clock)

    # 刚好在阈值内 → 可缓存
    small_key = _key(cache, user_id=1, args={"path": "/size/small"})
    cache.store(small_key, _ok("small", pad=64))
    assert cache.lookup(small_key) is not None
    cache.clear()

    for i in range(1_000):
        key = _key(cache, user_id=1, args={"path": f"/size/big/{i}"})
        cache.store(key, _ok("big", pad=4096))  # 序列化后远超 limit
        assert cache.lookup(key) is None
    assert len(cache) == 0
    assert cache.pending_metrics()["bypass"] >= 1_000

    # 不可 JSON 序列化的结果 → 无法度量大小，按超大处理（不缓存、不抛异常）
    weird = ToolResult(tool="file_read", ok=True, data={"blob": object()})
    weird_key = _key(cache, user_id=1, args={"path": "/size/weird"})
    cache.store(weird_key, weird)
    assert cache.lookup(weird_key) is None
    assert len(cache) == 0


# ---------------------------------------------------------------------------
# 8. 并发（8 线程 × 1,500 次）
# ---------------------------------------------------------------------------


def test_soak_threaded_access_is_consistent() -> None:
    clock = FakeClock()
    max_entries = 128
    cache = ToolResultCache(_settings(max_entries=max_entries, ttl_seconds=3600.0), clock=clock)
    errors: list[BaseException] = []
    counts = {"hits": 0, "misses": 0}
    counts_lock = threading.Lock()
    payloads = [_ok(f"t{i}") for i in range(64)]

    def worker(thread_no: int) -> None:
        hits = misses = 0
        try:
            user_id = thread_no + 1
            for i in range(SOAK_THREAD_OPS):
                idx = i % 64
                key = cache.key_for(
                    user_id=user_id,
                    agent_id=1,
                    tool="file_read",
                    args={"path": f"/th/{idx}"},
                    model="m1",
                )
                assert key is not None
                got = cache.lookup(key)
                if got is None:
                    misses += 1
                    cache.store(key, payloads[idx])
                else:
                    hits += 1
                    expected = f"t{idx}"
                    assert got.data["tag"] == expected, "命中值串到了别的键"
        except BaseException as exc:  # noqa: BLE001 - 收集后统一断言
            errors.append(exc)
        finally:
            with counts_lock:
                counts["hits"] += hits
                counts["misses"] += misses

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(SOAK_THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, f"并发访问出现异常：{errors[:3]}"
    total_ops = SOAK_THREADS * SOAK_THREAD_OPS
    metrics = cache.pending_metrics()
    assert metrics["hit"] == counts["hits"]
    assert metrics["miss"] == counts["misses"]
    assert metrics["bypass"] == 0
    assert sum(metrics.values()) == total_ops == 12_000
    assert metrics["hit"] > 0
    assert len(cache) <= max_entries


# ---------------------------------------------------------------------------
# 9. 观测回调异常不得打断缓存/工具链路
# ---------------------------------------------------------------------------


def test_soak_metrics_hook_failure_is_swallowed() -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=32), clock=clock)
    notified: list[int] = []

    def _boom() -> None:
        notified.append(1)
        raise RuntimeError("reporter down")

    cache.set_metrics_hook(_boom)
    for i in range(SOAK_HOOK_OPS):
        key = _key(cache, user_id=1, args={"path": f"/hook/{i % 32}"})
        got = cache.lookup(key)
        if got is None:
            cache.store(key, _ok(f"hook-{i % 32}"))
        else:
            assert got.data["tag"] == f"hook-{i % 32}"
    assert notified, "回调必须被调用（只是异常被吞掉）"
    assert len(cache) <= 32
    assert sum(cache.pending_metrics().values()) == SOAK_HOOK_OPS


# ---------------------------------------------------------------------------
# 10. 执行器接线（真实 _call_tool_handler_with_snapshot）：命中跳过 handler，
#     旁路工具/失败结果/关闭开关时每次都必须执行
# ---------------------------------------------------------------------------


def test_soak_orchestrator_wiring_hits_and_bypasses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings
    from app.core.orchestrator import _call_tool_handler_with_snapshot

    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", False)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)
    monkeypatch.setenv("VERBOT_TOOL_RESULT_CACHE_ENABLED", "true")
    monkeypatch.setenv("VERBOT_TOOL_RESULT_CACHE_TTL_SECONDS", "600")
    monkeypatch.setenv("VERBOT_TOOL_RESULT_CACHE_MAX_ENTRIES", "256")
    monkeypatch.setenv("VERBOT_TOOL_RESULT_CACHE_MAX_ENTRY_BYTES", "65536")
    # 指标上报器会 drain 计数器并尝试 HTTP POST；测试里把阈值推到不可达，
    # 保证 pending_metrics 是完整计数、且不产生任何网络调用。
    monkeypatch.setenv("VERBOT_TOOL_CACHE_METRICS_MIN_EVENTS", "1000000")
    monkeypatch.setenv("VERBOT_TOOL_CACHE_METRICS_FLUSH_SECONDS", "3600")
    reset_tool_cache_for_tests()
    executed = {"file_read": 0, "file_write": 0, "mcp": 0, "delegate": 0, "fail": 0}

    def make_handler(bucket: str, *, ok: bool = True):
        async def handler(**kwargs: Any) -> ToolResult:
            executed[bucket] += 1
            return ToolResult(tool=kwargs.pop("_tool", bucket), ok=ok, data={"n": executed[bucket]})

        return handler

    async def call(handler, name: str, args: dict[str, Any], user_id: int, agent_id: int = 1):
        return await _call_tool_handler_with_snapshot(
            handler,
            name=name,
            call_args=args,
            workspace_path="/ws",
            agent_id=agent_id,
            task_id=1,
            step_order=1,
            user_id=user_id,
        )

    read_handler = make_handler("file_read")
    write_handler = make_handler("file_write")
    mcp_handler = make_handler("mcp")
    delegate_handler = make_handler("delegate")
    fail_handler = make_handler("fail", ok=False)

    async def scenario() -> None:
        # 同租户同参数 400 次 → 只执行 1 次
        for _ in range(400):
            await call(read_handler, "file_read", {"path": "/ws/a.txt"}, user_id=7)
        # 跨租户 → 必须重新执行
        await call(read_handler, "file_read", {"path": "/ws/a.txt"}, user_id=8)
        # 200 次、100 个不同参数（各两次）→ 执行 100 次
        for i in range(200):
            await call(read_handler, "file_read", {"path": f"/ws/{i % 100}.txt"}, user_id=7)
        # 白名单外/副作用工具：每次都执行
        for _ in range(200):
            await call(write_handler, "file_write", {"path": "/ws/x.txt"}, user_id=7)
        for _ in range(100):
            await call(mcp_handler, "mcp__fs__write_file", {"path": "/ws/m.txt"}, user_id=7)
        for _ in range(100):
            await call(delegate_handler, "delegate", {"prompt": "go"}, user_id=7)
        # 失败结果同参数 50 次 → 每次都执行（不缓存）
        for _ in range(50):
            await call(fail_handler, "file_read", {"path": "/ws/fail.txt"}, user_id=7)

    try:
        asyncio.run(scenario())
        cache = cache_module.get_tool_cache()
        metrics = cache.pending_metrics()
    finally:
        reset_tool_cache_for_tests()

    assert executed["file_read"] == 1 + 1 + 100, executed
    assert executed["file_write"] == 200
    assert executed["mcp"] == 100
    assert executed["delegate"] == 100
    assert executed["fail"] == 50, "失败结果不得命中缓存"
    # 1,051 次 lookup：399 + 100 命中；1 + 1 + 100 + 50 未命中；400 旁路
    assert metrics == {"hit": 499, "miss": 152, "bypass": 400}, metrics
    assert len(cache) <= 256


def test_soak_orchestrator_wiring_disabled_executes_every_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import settings
    from app.core.orchestrator import _call_tool_handler_with_snapshot

    monkeypatch.setattr(settings, "tool_exec_ledger_enabled", False)
    monkeypatch.setattr(settings, "tool_readonly_retry_enabled", False)
    monkeypatch.delenv("VERBOT_TOOL_RESULT_CACHE_ENABLED", raising=False)
    reset_tool_cache_for_tests()
    calls = 0

    async def handler(**kwargs: Any) -> ToolResult:
        nonlocal calls
        calls += 1
        return ToolResult(tool="file_read", ok=True, data={"n": calls})

    async def scenario() -> None:
        for _ in range(300):
            await _call_tool_handler_with_snapshot(
                handler,
                name="file_read",
                call_args={"path": "/ws/same.txt"},
                workspace_path="/ws",
                agent_id=1,
                task_id=1,
                step_order=1,
                user_id=7,
            )

    try:
        asyncio.run(scenario())
        cache = cache_module.get_tool_cache()
        enabled = cache.enabled
        size = len(cache)
        metrics = cache.pending_metrics()
    finally:
        reset_tool_cache_for_tests()

    assert enabled is False
    assert calls == 300, "默认关闭时每次调用都必须真实执行（零缓存、全 bypass）"
    assert size == 0
    assert metrics == {"hit": 0, "miss": 0, "bypass": 0}