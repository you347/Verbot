#!/usr/bin/env python3
"""H4-01 只读工具结果缓存 soak 门禁（可直接运行，py3.14）。

用途
----
批量验证「只读工具结果缓存」上线前必须成立的核心不变量，输出 PASS/FAIL 与关键计数，
供 H4-01 验收复跑。**纯进程内**：假时钟 + 内存 LRU/TTL，不连 Redis / MySQL / Chroma /
Java / LLM，不读写 .env，也不发任何网络请求（不构造指标上报器）。

运行::

    py -3.14 scripts/gate_h4_tool_cache_soak.py

退出码：0 = 全部 PASS；1 = 有不变量失败；2 = 依赖/导入不可用。

覆盖的不变量
------------
1. env 未置 ``VERBOT_TOOL_RESULT_CACHE_ENABLED=true`` → 默认关闭；
2. 禁用时零缓存、零事件、每次调用都要真实执行；
3. 热点复用命中率与容量上限（``len <= max_entries``）；
4. 10,000 个唯一键写入后容量恒定、LRU 淘汰顺序正确；
5. TTL 到期（含边界）全部失效且不残留条目；
6. 租户 / Agent / 模型 / 参数哈希四维隔离，命中值不串；
7. 白名单外 + 写 / exec / delegate / MCP / 未登记工具永不缓存；
8. 失败结果（``ok=False``）不缓存；超大 / 不可序列化结果 bypass；
9. 指标守恒（hit+miss+bypass == lookup 次数）；
10. 多线程共享实例下无异常、无脏读、容量与计数守恒。
"""

from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
AI_PYTHON_DIR = REPO_ROOT / "ai-python"
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

# 控制台默认代码页可能不是 UTF-8（Windows cp936），显式固定输出编码，避免乱码。
try:  # pragma: no cover - 仅影响终端呈现
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
except Exception:  # noqa: BLE001
    pass

try:
    from app.core.tool_cache import (
        CACHEABLE_TOOLS,
        CacheKey,
        ToolCacheSettings,
        ToolResultCache,
        cache_enabled,
        is_cacheable,
    )
    from app.tools.base import ToolResult
    from app.tools.retry_policy import READ_ONLY_TOOLS
except Exception:  # noqa: BLE001 - 依赖缺失要给出可执行提示而不是堆栈
    print("[FAIL] 无法导入 ai-python 应用模块（请确认已安装 requirements）", flush=True)
    traceback.print_exc()
    raise SystemExit(2)

ENV_FLAG = "VERBOT_TOOL_RESULT_CACHE_ENABLED"

#: 与 tests/test_tool_cache_soak.py 同口径的「永不缓存」工具清单
NON_CACHEABLE_TOOLS = (
    "file_write",
    "office_docx_write",
    "shell_exec",
    "code_exec",
    "delegate",
    "mcp__fs__write_file",
    "mcp__fs__read_file",
    "system_monitor",
    "daymind_due_reminders",
    "unknown_tool",
)


class FakeClock:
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


def _ok(tag: str, *, pad: int = 32) -> ToolResult:
    return ToolResult(tool="file_read", ok=True, data={"tag": tag, "content": "x" * pad})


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
    if key is None:
        raise AssertionError("合法租户 + 白名单只读工具必须能生成缓存键")
    return key


class Gate:
    def __init__(self) -> None:
        self.checks = 0
        self.failures: list[str] = []
        self.totals = {
            "lookups": 0,
            "stores": 0,
            "hits": 0,
            "misses": 0,
            "bypasses": 0,
            "peak_entries": 0,
        }

    def check(self, label: str, ok: bool, detail: str = "") -> None:
        self.checks += 1
        if ok:
            print(f"[PASS] {label} :: {detail}", flush=True)
        else:
            self.failures.append(label)
            print(f"[FAIL] {label} :: {detail}", flush=True)

    def record(
        self,
        *,
        lookups: int = 0,
        stores: int = 0,
        metrics: Optional[dict[str, int]] = None,
        peak: int = 0,
    ) -> None:
        self.totals["lookups"] += lookups
        self.totals["stores"] += stores
        self.totals["peak_entries"] = max(self.totals["peak_entries"], peak)
        if metrics:
            for source, target in (
                ("hit", "hits"),
                ("miss", "misses"),
                ("bypass", "bypasses"),
            ):
                self.totals[target] += int(metrics.get(source, 0))


# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------


def scenario_default_off(gate: Gate) -> None:
    saved = os.environ.pop(ENV_FLAG, None)
    try:
        env_off = (cache_enabled() is False) and (
            ToolCacheSettings.from_env().enabled is False
        )
    finally:
        if saved is not None:
            os.environ[ENV_FLAG] = saved

    cache = ToolResultCache(_settings(enabled=False, max_entries=8), clock=FakeClock())
    for i in range(10_000):
        key = cache.key_for(
            user_id=1, agent_id=1, tool="file_read", args={"path": f"/off/{i}"}, model="m1"
        )
        if key is not None or cache.lookup(key) is not None:
            raise AssertionError("禁用时 key/lookup 必须恒为空")
        cache.store(key, _ok(f"off-{i}"))
    metrics = cache.pending_metrics()
    gate.check(
        "默认关闭（env 未置 true）",
        env_off,
        f"cache_enabled={cache_enabled()}",
    )
    gate.check(
        "禁用时零缓存零事件",
        cache.enabled is False and len(cache) == 0 and sum(metrics.values()) == 0,
        f"ops=10000 entries={len(cache)} metrics={metrics}",
    )
    gate.record(lookups=10_000, metrics=metrics)


def scenario_hot_loop(gate: Gate) -> None:
    rounds = 10_000
    hot_keys = 32
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=64), clock=clock)
    keys = [_key(cache, args={"path": f"/hot/{j}"}) for j in range(hot_keys)]
    peak = 0
    stores = 0
    for round_no in range(rounds):
        j = round_no % hot_keys
        key = keys[j]
        got = cache.lookup(key)
        if got is None:
            stores += 1
            cache.store(key, _ok(f"hot-{j}"))
        elif got.data["tag"] != f"hot-{j}":
            raise AssertionError("命中值串到了别的键")
        peak = max(peak, len(cache))
    metrics = cache.pending_metrics()
    expected_hits = rounds - hot_keys
    hit_ratio = metrics["hit"] / rounds
    gate.check(
        "热点命中率",
        metrics["hit"] == expected_hits and metrics["miss"] == hot_keys,
        f"lookups={rounds} hit={metrics['hit']} miss={metrics['miss']} ratio={hit_ratio:.4f}",
    )
    gate.check("热点容量上限", peak <= 64 and len(cache) == hot_keys, f"peak={peak} len={len(cache)}")
    gate.check(
        "热点指标守恒", sum(metrics.values()) == rounds, f"sum={sum(metrics.values())} lookups={rounds}"
    )
    gate.record(lookups=rounds, stores=stores, metrics=metrics, peak=peak)


def scenario_capacity(gate: Gate) -> None:
    max_entries = 128
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=max_entries), clock=clock)
    peak = 0
    keys: list[CacheKey] = []
    for i in range(10_000):
        key = _key(cache, args={"path": f"/uniq/{i}"})
        keys.append(key)
        cache.store(key, _ok(f"uniq-{i}", pad=8))
        peak = max(peak, len(cache))
    newest = cache.lookup(keys[-1])
    oldest = cache.lookup(keys[0])
    gate.check(
        "10,000 唯一键容量恒定",
        peak <= max_entries and len(cache) == max_entries,
        f"peak={peak} len={len(cache)} max={max_entries}",
    )
    gate.check(
        "LRU 淘汰顺序",
        newest is not None
        and newest.data["tag"] == "uniq-9999"
        and oldest is None,
        f"newest_hit={newest is not None} oldest_hit={oldest is not None}",
    )
    gate.record(lookups=2, stores=10_000, metrics=cache.pending_metrics(), peak=peak)


def scenario_ttl(gate: Gate) -> None:
    ttl = 30.0
    clock = FakeClock()
    cache = ToolResultCache(_settings(ttl_seconds=ttl, max_entries=4096), clock=clock)
    batch_a = [_key(cache, user_id=1, args={"path": f"/ttl/a/{i}"}) for i in range(2000)]
    for i, key in enumerate(batch_a):
        cache.store(key, _ok(f"a-{i}"))
    clock.advance(15.0)
    batch_b = [_key(cache, user_id=2, args={"path": f"/ttl/b/{i}"}) for i in range(1000)]
    for i, key in enumerate(batch_b):
        cache.store(key, _ok(f"b-{i}"))

    clock.advance(14.9)
    fresh = sum(1 for key in batch_a if cache.lookup(key) is not None)
    fresh += sum(1 for key in batch_b if cache.lookup(key) is not None)

    clock.advance(0.2)
    expired = sum(1 for key in batch_a if cache.lookup(key) is None)
    alive = sum(1 for key in batch_b if cache.lookup(key) is not None)
    len_after_expiry = len(cache)

    boundary = _key(cache, user_id=3, args={"path": "/ttl/boundary"})
    cache.store(boundary, _ok("boundary"))
    clock.advance(ttl)
    boundary_expired = cache.lookup(boundary) is None
    rest_expired = all(cache.lookup(key) is None for key in batch_b)

    gate.check("TTL 内全部命中", fresh == 3000, f"fresh={fresh}/3000")
    gate.check(
        "TTL 跨批次过期",
        expired == 2000 and alive == 1000 and len_after_expiry == 1000,
        f"expired={expired}/2000 alive={alive}/1000 len_after_expiry={len_after_expiry}",
    )
    gate.check(
        "TTL 边界（age==ttl 即过期）与清空",
        boundary_expired and rest_expired and len(cache) == 0,
        f"boundary_expired={boundary_expired} len={len(cache)}",
    )
    gate.record(lookups=3000 + 3000 + 1 + 1000, stores=3001)


def scenario_isolation(gate: Gate) -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=4096), clock=clock)
    keys: dict[tuple[int, int, str, int], CacheKey] = {}
    for user_id in range(1, 6):
        for agent_id in range(1, 5):
            for model in ("m1", "m2"):
                for idx in range(25):
                    key = _key(
                        cache,
                        user_id=user_id,
                        agent_id=agent_id,
                        model=model,
                        args={"path": f"/iso/{idx}"},
                    )
                    keys[(user_id, agent_id, model, idx)] = key
                    cache.store(key, _ok(f"u{user_id}-a{agent_id}-{model}-{idx}"))
    distinct = len(set(keys.values()))
    hits = 0
    for (user_id, agent_id, model, idx), key in keys.items():
        got = cache.lookup(key)
        if got is not None and got.data["tag"] == f"u{user_id}-a{agent_id}-{model}-{idx}":
            hits += 1
    cross_tenant_miss = 0
    for i in range(1_000):
        other = _key(cache, user_id=999, agent_id=1, model="m1", args={"path": f"/iso/{i % 25}"})
        if cache.lookup(other) is None:
            cross_tenant_miss += 1
    order_free = _key(cache, user_id=7, args={"a": 1, "b": [2, 3]}) == _key(
        cache, user_id=7, args={"b": [2, 3], "a": 1}
    )
    gate.check(
        "租户/Agent/模型/参数隔离",
        distinct == 1000 and hits == 1000,
        f"combos=1000 distinct_keys={distinct} payload_hits={hits}",
    )
    gate.check(
        "跨租户不共享命中",
        cross_tenant_miss == 1_000,
        f"cross_tenant_miss={cross_tenant_miss}/1000",
    )
    gate.check("参数哈希与键顺序无关", order_free, f"order_free={order_free}")
    gate.record(lookups=2_000, stores=1_000, metrics=cache.pending_metrics())


def scenario_non_cacheable(gate: Gate) -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=64), clock=clock)
    calls = 0
    for _ in range(500):
        for tool in NON_CACHEABLE_TOOLS:
            if is_cacheable(tool):
                raise AssertionError(f"{tool} 必须是不可缓存")
            key = cache.key_for(
                user_id=1, agent_id=1, tool=tool, args={"path": "/same"}, model="m1"
            )
            if key is not None:
                raise AssertionError(f"{tool} 不应生成缓存键")
            if cache.lookup(key) is not None:
                raise AssertionError(f"{tool} 不应有命中")
            cache.store(key, _ok("nope"))
            calls += 1
    metrics = cache.pending_metrics()
    whitelist_sane = CACHEABLE_TOOLS <= READ_ONLY_TOOLS and not any(
        name.startswith("mcp__") for name in CACHEABLE_TOOLS
    )
    gate.check(
        "白名单外/副作用工具永不缓存",
        len(cache) == 0 and metrics["hit"] == 0 and metrics["bypass"] == calls,
        f"calls={calls} bypass={metrics['bypass']} entries={len(cache)}",
    )
    gate.check(
        "白名单口径",
        whitelist_sane and not ({"delegate", "shell_exec", "code_exec"} & CACHEABLE_TOOLS),
        f"whitelist={sorted(CACHEABLE_TOOLS)}",
    )
    gate.record(lookups=calls, metrics=metrics)


def scenario_failures(gate: Gate) -> None:
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=256), clock=clock)
    failures = (
        ToolResult(tool="file_read", ok=False, error_code="tool_error", message="boom"),
        ToolResult(tool="file_read", ok=False, error_code="tool_timeout", message="timeout"),
        ToolResult(tool="file_read", ok=False, error_code="blocked", message="denied"),
    )
    misses = 0
    for i in range(2_000):
        key = _key(cache, args={"path": f"/fail/{i % 100}"})
        cache.store(key, failures[i % 3])
        if cache.lookup(key) is None:
            misses += 1
    metrics = cache.pending_metrics()
    after_ok = _key(cache, args={"path": "/fail/0"})
    cache.store(after_ok, _ok("recovered"))
    recovered = cache.lookup(after_ok)
    gate.check(
        "失败结果不缓存",
        misses == 2_000 and len(cache) == 1 and metrics["hit"] == 0,
        f"misses={misses}/2000 entries_after_failures=0",
    )
    gate.check(
        "失败不污染后续成功写入",
        recovered is not None and recovered.data["tag"] == "recovered",
        f"recovered={recovered is not None}",
    )
    gate.record(lookups=2_000 + 1, stores=2_001, metrics=metrics)


def scenario_oversized(gate: Gate) -> None:
    limit = 1024
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entry_bytes=limit), clock=clock)
    small = _key(cache, args={"path": "/size/small"})
    cache.store(small, _ok("small", pad=64))
    small_ok = cache.lookup(small) is not None
    cache.clear()
    bypassed = 0
    before = cache.pending_metrics()["bypass"]
    for i in range(2_000):
        key = _key(cache, args={"path": f"/size/big/{i}"})
        cache.store(key, _ok("big", pad=4096))
        if cache.lookup(key) is None:
            bypassed += 1
    weird = _key(cache, args={"path": "/size/weird"})
    cache.store(weird, ToolResult(tool="file_read", ok=True, data={"blob": object()}))
    weird_not_cached = cache.lookup(weird) is None
    added_bypass = cache.pending_metrics()["bypass"] - before
    gate.check(
        "超大结果 bypass 且不占容量",
        small_ok and bypassed == 2_000 and len(cache) == 0 and added_bypass >= 2_000,
        f"under_limit_cached={small_ok} bypassed={bypassed}/2000 bypass_metric={added_bypass}",
    )
    gate.check(
        "不可序列化结果不缓存",
        weird_not_cached,
        f"weird_cached={not weird_not_cached}",
    )
    gate.record(lookups=2_002, stores=2_002, metrics=cache.pending_metrics())


def scenario_threads(gate: Gate) -> None:
    threads_count = 4
    ops = 2_500
    max_entries = 64
    clock = FakeClock()
    cache = ToolResultCache(_settings(max_entries=max_entries, ttl_seconds=3600.0), clock=clock)
    payloads = [_ok(f"t{i}") for i in range(24)]
    errors: list[str] = []
    hits = 0
    misses = 0
    counts_lock = threading.Lock()

    def worker(thread_no: int) -> None:
        nonlocal hits, misses
        local_hits = local_misses = 0
        try:
            user_id = thread_no + 1
            for i in range(ops):
                idx = i % 24
                key = cache.key_for(
                    user_id=user_id,
                    agent_id=1,
                    tool="file_read",
                    args={"path": f"/th/{idx}"},
                    model="m1",
                )
                if key is None:
                    raise AssertionError("合法调用不应 bypass")
                got = cache.lookup(key)
                if got is None:
                    local_misses += 1
                    cache.store(key, payloads[idx])
                else:
                    local_hits += 1
                    if got.data["tag"] != f"t{idx}":
                        raise AssertionError("并发命中值串键")
        except BaseException as exc:  # noqa: BLE001
            errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            with counts_lock:
                hits += local_hits
                misses += local_misses

    threads = [
        threading.Thread(target=worker, args=(n,), name=f"soak-{n}") for n in range(threads_count)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)

    metrics = cache.pending_metrics()
    total = threads_count * ops
    gate.check(
        "并发无异常/无脏读",
        not errors and not any(thread.is_alive() for thread in threads),
        f"threads={threads_count} ops={total} errors={errors[:3]}",
    )
    gate.check(
        "并发计数与容量守恒",
        metrics["hit"] == hits
        and metrics["miss"] == misses
        and metrics["bypass"] == 0
        and sum(metrics.values()) == total
        and len(cache) <= max_entries,
        f"hit={metrics['hit']} miss={metrics['miss']} sum={sum(metrics.values())}/{total} "
        f"len={len(cache)}<={max_entries}",
    )
    gate.record(lookups=total, stores=metrics["miss"], metrics=metrics, peak=len(cache))


SCENARIOS: tuple[tuple[str, Callable[[Gate], None]], ...] = (
    ("默认关闭 / 禁用零缓存", scenario_default_off),
    ("热点命中率", scenario_hot_loop),
    ("容量上限 10k 唯一键", scenario_capacity),
    ("TTL 过期", scenario_ttl),
    ("租户/模型/参数隔离", scenario_isolation),
    ("白名单外工具", scenario_non_cacheable),
    ("失败结果", scenario_failures),
    ("超大结果", scenario_oversized),
    ("并发", scenario_threads),
)


def main() -> int:
    started = time.perf_counter()
    print("[H4-01] tool result cache soak gate (py3.14, in-memory only)", flush=True)
    gate = Gate()
    for name, scenario in SCENARIOS:
        try:
            scenario(gate)
        except BaseException as exc:  # noqa: BLE001 - 场景异常也要计入 FAIL 并继续
            gate.failures.append(name)
            gate.checks += 1
            print(f"[FAIL] {name} :: {type(exc).__name__}: {exc}", flush=True)
            traceback.print_exc()

    elapsed_ms = (time.perf_counter() - started) * 1000
    totals = gate.totals
    status = "PASS" if not gate.failures else "FAIL"
    print(
        f"RESULT: {status} checks={gate.checks} failed={len(gate.failures)} "
        f"lookups={totals['lookups']} stores={totals['stores']} "
        f"hits={totals['hits']} misses={totals['misses']} bypasses={totals['bypasses']} "
        f"peak_entries={totals['peak_entries']} elapsed_ms={elapsed_ms:.0f}",
        flush=True,
    )
    if gate.failures:
        print("FAILED: " + "; ".join(gate.failures), flush=True)
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())