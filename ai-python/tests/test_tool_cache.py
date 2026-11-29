"""H4-01 单测：只读工具结果缓存。

覆盖卡面要求的红线：
- 白名单外恒 miss/bypass；副作用工具命中恒 0；
- 跨租户不串（user_id 进键）；
- TTL 过期失效；
- 键冲突（不同维度 → 不同键）；
- 默认关闭时零行为；
- 命中返回副本（防跨调用污染）；
- 指标 hit/miss/bypass 计数可 drain。
"""

from __future__ import annotations

import asyncio

import pytest

from app.core import tool_cache as cache_module
from app.core.tool_cache import (
    CACHEABLE_TOOLS,
    ToolCacheSettings,
    ToolResultCache,
    is_cacheable,
    whitelist_violations,
)
from app.tools.base import ToolResult
from app.tools.retry_policy import READ_ONLY_TOOLS, SideEffect, ToolRetrySpec


def _settings(**overrides) -> ToolCacheSettings:
    base = dict(
        enabled=True,
        ttl_seconds=10.0,
        max_entries=8,
        max_entry_bytes=4096,
        metrics_flush_seconds=3600.0,
        metrics_min_events=1000,
    )
    base.update(overrides)
    return ToolCacheSettings(**base)


def _result(tool: str = "file_read", payload: dict | None = None) -> ToolResult:
    return ToolResult(tool=tool, ok=True, data=payload or {"content": "hello"})


class _Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_whitelist_is_subset_of_read_only_tools() -> None:
    """白名单必须是只读集合的子集（不靠名字猜，靠显式声明）。"""
    assert whitelist_violations() == ()
    assert CACHEABLE_TOOLS <= READ_ONLY_TOOLS


def test_cacheable_requires_both_whitelist_and_readonly_spec(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert is_cacheable("file_read") is True
    # 只读但不在白名单（易变/昂贵无收益）：不缓存
    assert is_cacheable("system_monitor") is False
    # 写工具 / exec / MCP / delegate / 未知工具：永远不缓存
    for name in ("file_write", "office_docx_write", "shell_exec", "code_exec",
                 "delegate", "mcp__fs__write_file", "unknown_tool"):
        assert is_cacheable(name) is False

    # spec 说不是只读 → 即使白名单里有也不缓存（防白名单残留已改写的工具）
    monkeypatch.setattr(
        cache_module,
        "default_retry_spec",
        lambda name: ToolRetrySpec(side_effect=SideEffect.UNKNOWN),
    )
    assert is_cacheable("file_read") is False


def test_disabled_cache_is_noop() -> None:
    cache = ToolResultCache(_settings(enabled=False), clock=_Clock())
    assert cache.enabled is False
    key = cache.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    assert key is None
    assert cache.lookup(key) is None
    cache.store(key, _result())
    assert len(cache) == 0


def test_side_effect_tools_never_hit() -> None:
    """副作用工具：即使被强行喂 key，也不会有任何命中。"""
    cache = ToolResultCache(_settings(), clock=_Clock())
    key = cache.key_for(user_id=1, agent_id=1, tool="file_write", args={"path": "/a"}, model="m")
    assert key is None
    assert cache.lookup(key) is None
    assert cache.pending_metrics()["hit"] == 0
    assert cache.pending_metrics()["bypass"] >= 1


def test_hit_returns_copy_not_shared_object() -> None:
    cache = ToolResultCache(_settings(), clock=_Clock())
    key = cache.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    cache.store(key, _result(payload={"content": "hello"}))
    first = cache.lookup(key)
    second = cache.lookup(key)
    assert first is not None and second is not None
    assert first is not second
    assert first.data == {"content": "hello"}
    first.data["content"] = "mutated"
    assert cache.lookup(key).data == {"content": "hello"}
    assert cache.pending_metrics()["hit"] == 3


def test_cross_tenant_isolation() -> None:
    cache = ToolResultCache(_settings(), clock=_Clock())
    key_a = cache.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    key_b = cache.key_for(user_id=2, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    assert key_a != key_b
    cache.store(key_a, _result(payload={"secret": "u1"}))
    assert cache.lookup(key_b) is None
    assert cache.pending_metrics()["hit"] == 0
    assert cache.pending_metrics()["miss"] == 1


def test_key_covers_every_dimension() -> None:
    """键冲突测试：任一维度变化都必须换键。"""
    base = dict(user_id=1, agent_id=10, tool="file_read", args={"path": "/a"}, model="m1")
    keys = {
        ToolResultCache(_settings(), clock=_Clock()).key_for(**base),
        ToolResultCache(_settings(), clock=_Clock()).key_for(**{**base, "user_id": 2}),
        ToolResultCache(_settings(), clock=_Clock()).key_for(**{**base, "agent_id": 11}),
        ToolResultCache(_settings(), clock=_Clock()).key_for(**{**base, "model": "m2"}),
        ToolResultCache(_settings(), clock=_Clock()).key_for(**{**base, "tool": "office_read"}),
        ToolResultCache(_settings(), clock=_Clock()).key_for(**{**base, "args": {"path": "/b"}}),
    }
    assert len(keys) == 6

    # 参数顺序不影响哈希（canonical_args_hash 口径）
    cache = ToolResultCache(_settings(), clock=_Clock())
    k1 = cache.key_for(user_id=1, agent_id=1, tool="file_read",
                       args={"a": 1, "b": [2, 3]}, model="m")
    k2 = cache.key_for(user_id=1, agent_id=1, tool="file_read",
                       args={"b": [2, 3], "a": 1}, model="m")
    assert k1 == k2


def test_ttl_expiry() -> None:
    clock = _Clock()
    cache = ToolResultCache(_settings(ttl_seconds=10), clock=clock)
    key = cache.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    cache.store(key, _result())
    assert cache.lookup(key) is not None
    clock.now += 9.9
    assert cache.lookup(key) is not None
    clock.now += 0.2
    assert cache.lookup(key) is None
    assert len(cache) == 0
    metrics = cache.pending_metrics()
    assert metrics["hit"] == 2 and metrics["miss"] == 1


def test_lru_evicts_oldest_entry() -> None:
    clock = _Clock()
    cache = ToolResultCache(_settings(max_entries=2), clock=clock)
    keys = [
        cache.key_for(user_id=1, agent_id=1, tool="file_read",
                      args={"path": f"/{i}"}, model="m")
        for i in range(3)
    ]
    for key in keys[:2]:
        cache.store(key, _result(payload={"path": key.args_hash}))
    cache.lookup(keys[0])  # 命中把 keys[0] 移到队尾
    cache.store(keys[2], _result(payload={"path": "third"}))
    assert cache.lookup(keys[1]) is None, "最久未使用应被淘汰"
    assert cache.lookup(keys[0]) is not None
    assert cache.lookup(keys[2]) is not None


def test_oversized_or_failed_result_not_cached() -> None:
    cache = ToolResultCache(_settings(max_entry_bytes=80), clock=_Clock())
    key = cache.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    cache.store(key, _result(payload={"content": "x" * 500}))
    assert cache.lookup(key) is None
    assert cache.pending_metrics()["bypass"] == 1

    failed = ToolResult(tool="file_read", ok=False, message="boom", error_code="tool_error")
    cache2 = ToolResultCache(_settings(), clock=_Clock())
    key2 = cache2.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/b"}, model="m")
    cache2.store(key2, failed)
    assert cache2.lookup(key2) is None
    assert len(cache2) == 0


def test_metrics_drain_resets_counters() -> None:
    cache = ToolResultCache(_settings(), clock=_Clock())
    key = cache.key_for(user_id=1, agent_id=1, tool="file_read", args={"path": "/a"}, model="m")
    cache.store(key, _result())
    cache.lookup(key)
    cache.lookup(cache.key_for(user_id=1, agent_id=1, tool="file_read",
                              args={"path": "/b"}, model="m"))
    drained = cache.drain_metrics()
    assert drained == {"hit": 1, "miss": 1, "bypass": 0}
    assert cache.pending_metrics() == {"hit": 0, "miss": 0, "bypass": 0}


# ---------------------------------------------------------------------------
# 与执行器接线（真实调用 _call_tool_handler_with_snapshot）
# ---------------------------------------------------------------------------


def test_orchestrator_uses_cache_on_repeat_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """同一参数第二次调用不再进 handler；跨租户第二次仍执行。"""
    from app.core.orchestrator import _call_tool_handler_with_snapshot

    monkeypatch.setenv("VERBOT_TOOL_RESULT_CACHE_ENABLED", "true")
    monkeypatch.setenv("VERBOT_TOOL_RESULT_CACHE_TTL_SECONDS", "60")
    cache_module.reset_tool_cache_for_tests()

    calls: list[int] = []

    async def handler(*, path=None, workspace_path=None):  # noqa: ANN001, ANN202
        calls.append(1)
        return ToolResult(tool="file_read", ok=True, data={"content": "hello"})

    async def call(user_id: int):
        return await _call_tool_handler_with_snapshot(
            handler,
            name="file_read",
            call_args={"path": "/ws/a.txt"},
            workspace_path="/ws",
            agent_id=1,
            task_id=1,
            step_order=1,
            user_id=user_id,
        )

    async def scenario():
        return await call(7), await call(7), await call(8)

    try:
        first, second, other_tenant = asyncio.run(scenario())
    finally:
        cache_module.reset_tool_cache_for_tests()

    assert len(calls) == 2, "同租户第二次必须命中缓存；不同租户必须重新执行"
    assert first is not None and second is not None
    assert second.data == first.data
    assert other_tenant.data == first.data
