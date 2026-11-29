"""R-10P：团队等待/状态治理（Python 泳道）定向单测。

覆盖
----
1. ``register_team_supervisor`` 启动父 run 心跳（幂等、不重复/不双停）；
2. 终态（done/error/cancelled）best-effort 删除 thread checkpoint，挂起不删；
3. ``agent:status`` Hash TTL（默认 90s 可配、写入续期、读不伪造）——见 test_state.py；
4. ``TaskExecuteRequest.parent_task_id``：父存在/深度 ≤2/delegate 或团队子任务才允许；
5. ``/input`` resume 幂等（task_id+content_hash+input_type 10 分钟一次，Redis/内存兜底）。

全部 fake：不连 Redis/Java/LLM；checkpointer 用记录型假件。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core import state as state_module  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.schemas.internal import AgentConfig, TaskExecuteRequest, TaskMandate  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _agent_config(agent_id: int = 1) -> AgentConfig:
    return AgentConfig(id=agent_id, name="测试Agent", system_prompt="你是助手。")


def _ctx(task_id: int, *, parent_task_id: Optional[int] = None) -> "orch.TaskRunContext":
    return orch.TaskRunContext(
        task_id=task_id,
        agent_id=1,
        user_id=7,
        command_mode="goal",  # type: ignore[arg-type]
        workspace_path="ws",
        input_text="帮我看看",
        agent_config=_agent_config(),
        session_id=f"sess-{task_id}",
        run_id=f"run-{task_id}",
        parent_task_id=parent_task_id,
    )


def _payload(
    task_id: int,
    *,
    parent_task_id: Optional[int] = None,
    user_id: int = 7,
) -> TaskExecuteRequest:
    return TaskExecuteRequest(
        task_id=task_id,
        agent_id=1,
        user_id=user_id,
        session_id=f"sess-{task_id}",
        run_id=f"run-{task_id}",
        agent_config=_agent_config(),
        input_text="子任务输入",
        command_mode="goal",
        workspace_path=str(AI_PYTHON_DIR),
        mandate=TaskMandate(
            mandate_id=1,
            scope={"workspace_path": str(AI_PYTHON_DIR), "allowed_tools": ["file_read"]},
            policy_version="pv-test",
        ),
        parent_task_id=parent_task_id,
    )


class _FakeRedis:
    """最小异步 Redis 替身：get/set(nx,ex)/delete/setex。"""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> Optional[str]:
        return self.store.get(key)

    async def set(
        self, key: str, value: str, *, nx: bool = False, ex: Optional[int] = None
    ) -> Any:
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0


class _FakeCheckpointer:
    """记录被删除的 thread（异步 delete API，等价 _ThreadedSqliteSaver）。"""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def adelete_thread(self, thread_id: str) -> None:
        self.deleted.append(thread_id)


class _SyncCheckpointer:
    """同步 delete_thread API（官方 SqliteSaver 形态）。"""

    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete_thread(self, thread_id: str) -> None:
        self.deleted.append(thread_id)


async def _noop(*args: Any, **kwargs: Any) -> None:
    return None


async def _noop_short_term(*args: Any, **kwargs: Any) -> list[dict[str, str]]:
    return []


# ---------------------------------------------------------------------------
# 一、register_team_supervisor：父 run 心跳（幂等、不双停）
# ---------------------------------------------------------------------------


def test_register_team_supervisor_starts_single_heartbeat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    started: list[tuple[int, str]] = []

    async def fake_loop(task_id: int, run_id: str) -> None:
        started.append((task_id, run_id))
        await asyncio.Event().wait()

    monkeypatch.setattr(orch, "_run_heartbeat_loop_for", fake_loop)

    async def scenario() -> None:
        first = orch.register_team_supervisor(
            parent_task_id=70001, user_id=7, child_task_ids=[11], run_id="run-parent"
        )
        heartbeat = orch._run_heartbeat_tasks[70001]
        # 重复登记：复用 ctx 与心跳，不重复创建
        second = orch.register_team_supervisor(
            parent_task_id=70001, user_id=7, child_task_ids=[11, 12], run_id="run-parent"
        )
        assert second is first
        assert orch._run_heartbeat_tasks[70001] is heartbeat
        await asyncio.sleep(0)
        assert started == [(70001, "run-parent")]
        assert first.child_task_ids == {11, 12}

        orch.unregister_team_supervisor(70001)
        assert orch.get_run_context(70001) is None
        assert 70001 not in orch._run_heartbeat_tasks
        # 重复注销幂等
        orch.unregister_team_supervisor(70001)
        try:
            await heartbeat
            raise AssertionError("心跳应已被取消")
        except asyncio.CancelledError:
            pass

    run(scenario())


def test_unregister_does_not_stop_foreign_heartbeat_or_ctx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未登记（旧 supervisor/别处）的父任务：注销是 no-op，不停别人的心跳。"""
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})

    async def scenario() -> None:
        async def _forever() -> None:
            await asyncio.Event().wait()

        foreign = asyncio.create_task(_forever())
        orch._run_heartbeat_tasks[70002] = foreign
        old_ctx = _ctx(70002)
        old_ctx.is_supervisor = True
        orch._running_tasks[70002] = old_ctx

        orch.unregister_team_supervisor(70002)

        assert orch.get_run_context(70002) is old_ctx
        assert orch._run_heartbeat_tasks[70002] is foreign
        assert not foreign.cancelled()

        foreign.cancel()
        try:
            await foreign
        except asyncio.CancelledError:
            pass

    run(scenario())
    orch._running_tasks.pop(70002, None)


def test_register_reuses_old_supervisor_ctx_without_duplicate_heartbeat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """父任务已被旧 supervisor 登记：团队登记只复用，不覆盖、不重复心跳/双停。"""
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})

    async def scenario() -> None:
        async def _forever() -> None:
            await asyncio.Event().wait()

        old_ctx = _ctx(70003)
        old_ctx.is_supervisor = True
        old_ctx.child_task_ids.add(21)
        orch._running_tasks[70003] = old_ctx
        heartbeat = asyncio.create_task(_forever())
        orch._run_heartbeat_tasks[70003] = heartbeat

        ctx = orch.register_team_supervisor(
            parent_task_id=70003, user_id=7, child_task_ids=[22], run_id="run-70003"
        )
        assert ctx is old_ctx
        assert 22 in old_ctx.child_task_ids
        assert orch._run_heartbeat_tasks[70003] is heartbeat

        orch.unregister_team_supervisor(70003)
        assert orch.get_run_context(70003) is old_ctx
        assert orch._run_heartbeat_tasks[70003] is heartbeat

        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass

    run(scenario())
    orch._running_tasks.pop(70003, None)


def test_heartbeat_renews_agent_status_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """run 心跳同时续期 agent:status（30s 心跳 < 90s TTL，不瞬变 idle）。"""
    monkeypatch.setattr(orch, "RUN_HEARTBEAT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_run_heartbeat_status_targets", {})
    renewed: list[tuple[int, int]] = []

    async def fake_touch(user_id: int, agent_id: int, **kwargs: Any) -> bool:
        renewed.append((user_id, agent_id))
        return True

    class _Java:
        async def report_run_heartbeat(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(state_module, "touch_agent_status", fake_touch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _Java()
    )

    async def scenario() -> None:
        orch._start_run_heartbeat_for(70301, "run-70301", user_id=7, agent_id=1)
        heartbeat = orch._run_heartbeat_tasks[70301]
        await asyncio.sleep(0.05)
        orch._stop_run_heartbeat(70301)
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass

    run(scenario())
    assert renewed and renewed[0] == (7, 1)
    assert 70301 not in orch._run_heartbeat_status_targets


def test_parent_run_heartbeat_reports_task_and_run_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """团队父 run 心跳真的上报（task_id, run_id）→ Java ``task_runs.heartbeat_at``。

    R-10J 缺陷回归：Java 不建父 run 时该上报 404 空转，父任务只能靠
    ``tasks.updated_at`` 判存活，成员完成后的汇总期会被看门狗误杀。
    """
    monkeypatch.setattr(orch, "RUN_HEARTBEAT_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_run_heartbeat_status_targets", {})
    calls: list[tuple[int, str]] = []

    class _Java:
        async def report_run_heartbeat(
            self, task_id: int, run_id: str, **kwargs: Any
        ) -> dict[str, Any]:
            calls.append((task_id, run_id))
            return {}

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _Java()
    )

    async def scenario() -> None:
        orch._start_run_heartbeat_for(70401, "run-parent-70401")
        heartbeat = orch._run_heartbeat_tasks[70401]
        await asyncio.sleep(0.05)
        orch._stop_run_heartbeat(70401)
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass

    run(scenario())
    assert calls and calls[0] == (70401, "run-parent-70401")
    assert 70401 not in orch._run_heartbeat_tasks


def test_parent_run_heartbeat_without_run_id_skips_and_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """run_id 缺失：不建心跳协程、不伪造 run_id，只 WARN（旧客户端行为不变）。"""
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    monkeypatch.setattr(orch, "_run_heartbeat_status_targets", {})

    with caplog.at_level(logging.WARNING):
        orch._start_run_heartbeat_for(70402, None, user_id=7, agent_id=1)

    assert 70402 not in orch._run_heartbeat_tasks, "缺 run_id 时不得创建空转心跳"
    assert any("缺少 run_id" in record.getMessage() for record in caplog.records)
    # 状态续期目标仍可登记（心跳续期 agent:status 与 run 心跳解耦）
    assert orch._run_heartbeat_status_targets.get(70402) == (7, 1)


# ---------------------------------------------------------------------------
# 二、终态 checkpoint 清理（挂起不删）
# ---------------------------------------------------------------------------


def _patch_terminal_io(monkeypatch: pytest.MonkeyPatch, redis: _FakeRedis) -> None:
    monkeypatch.setattr(state_module, "get_redis", lambda: redis)
    monkeypatch.setattr(state_module, "set_agent_status", _noop)
    monkeypatch.setattr(orch, "_load_short_term_context", _noop_short_term)
    for name in (
        "_emit_semantic_event",
        "_emit_agent_status_with_pet",
        "_emit_persistent_notify",
        "_emit_tts_request_for",
        "_run_proactive_hook",
    ):
        monkeypatch.setattr(orch, name, _noop)


def test_done_deletes_thread_checkpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = _FakeRedis()
    _patch_terminal_io(monkeypatch, redis)
    fake_cp = _FakeCheckpointer()
    monkeypatch.setattr(orch, "_checkpointer_singleton", fake_cp)

    class _OkGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"final_output": "ok"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _OkGraph())
    ctx = _ctx(70011)
    orch._running_tasks[70011] = ctx

    run(orch._run_task_graph(ctx))

    assert fake_cp.deleted == ["task:70011", "task:70011:worker"]


def test_suspended_plan_keeps_checkpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = _FakeRedis()
    _patch_terminal_io(monkeypatch, redis)
    fake_cp = _FakeCheckpointer()
    monkeypatch.setattr(orch, "_checkpointer_singleton", fake_cp)

    class _InterruptGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            return {"__interrupt__": [object()], "plan_steps": [{"description": "p1"}]}

    class _FakeJavaClient:
        async def report_task_status(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _InterruptGraph())
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    ctx = _ctx(70012)
    orch._running_tasks[70012] = ctx

    run(orch._run_task_graph(ctx))

    assert ctx.waiting_confirmation is True
    assert fake_cp.deleted == [], "挂起（waiting_input）不得删除 checkpoint"


def test_cancelled_deletes_thread_checkpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = _FakeRedis()
    _patch_terminal_io(monkeypatch, redis)
    fake_cp = _FakeCheckpointer()
    monkeypatch.setattr(orch, "_checkpointer_singleton", fake_cp)

    started = asyncio.Event()

    class _SlowGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            started.set()
            await asyncio.sleep(60)
            return {}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _SlowGraph())
    ctx = _ctx(70013)

    async def scenario() -> None:
        orch._running_tasks[70013] = ctx
        handle = asyncio.create_task(orch._run_task_graph(ctx))
        orch._task_handles[70013] = handle
        await started.wait()
        await orch.stop_task(70013)
        try:
            await handle
        except asyncio.CancelledError:
            pass

    run(scenario())
    assert ctx.cancelled is True
    assert set(fake_cp.deleted) == {"task:70013", "task:70013:worker"}


def test_error_deletes_thread_checkpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = _FakeRedis()
    _patch_terminal_io(monkeypatch, redis)
    fake_cp = _FakeCheckpointer()
    monkeypatch.setattr(orch, "_checkpointer_singleton", fake_cp)

    class _BoomGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            raise RuntimeError("boom")

    class _FakeJavaClient:
        async def report_task_status(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return {}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _BoomGraph())
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    ctx = _ctx(70014)
    orch._running_tasks[70014] = ctx

    run(orch._run_task_graph(ctx))

    assert set(fake_cp.deleted) == {"task:70014", "task:70014:worker"}


def test_sync_delete_thread_api_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    sync_cp = _SyncCheckpointer()
    monkeypatch.setattr(orch, "_checkpointer_singleton", sync_cp)
    run(orch._delete_task_thread_checkpoints(_ctx(70015)))
    assert sync_cp.deleted == ["task:70015", "task:70015:worker"]


def test_checkpoint_cleanup_skipped_when_backend_not_initialized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(orch, "_checkpointer_singleton", None)
    run(orch._delete_task_thread_checkpoints(_ctx(70016)))  # 不抛异常即通过


# ---------------------------------------------------------------------------
# 三、TaskExecuteRequest.parent_task_id（存在 / 深度 ≤2 / delegate|团队）
# ---------------------------------------------------------------------------


def test_parent_absent_keeps_legacy_behavior() -> None:
    payload = _payload(70101)
    assert payload.parent_task_id is None
    assert orch._validate_parent_task_link(payload) is None


def test_parent_missing_rejected() -> None:
    with pytest.raises(ApiError) as info:
        orch._validate_parent_task_link(_payload(70102, parent_task_id=999999))
    assert info.value.http_status == 400
    assert "parent_task_missing" in info.value.message


def test_parent_must_be_supervisor_child() -> None:
    parent_ctx = _ctx(70103)
    orch._running_tasks[70103] = parent_ctx  # 普通运行中任务（非 supervisor、无子登记）
    try:
        with pytest.raises(ApiError) as info:
            orch._validate_parent_task_link(_payload(70104, parent_task_id=70103))
        assert "parent_not_leader" in info.value.message
    finally:
        orch._running_tasks.pop(70103, None)


def test_team_child_parent_accepted_and_depth_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    orch.register_team_supervisor(
        parent_task_id=70105, user_id=7, child_task_ids=[70106], run_id=""
    )
    try:
        assert orch._validate_parent_task_link(_payload(70106, parent_task_id=70105)) == 70105
        assert orch._task_parent_links[70106] == 70105
        # 模拟第 2 层子任务已在运行：再挂子任务即第 3 层，一律拒绝
        orch._running_tasks[70106] = _ctx(70106, parent_task_id=70105)
        with pytest.raises(ApiError) as info:
            orch._validate_parent_task_link(_payload(70107, parent_task_id=70106))
        assert "parent_depth_exceeded" in info.value.message
    finally:
        orch._running_tasks.pop(70106, None)
        orch.unregister_team_supervisor(70105)


def test_parent_user_mismatch_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    orch.register_team_supervisor(
        parent_task_id=70108, user_id=7, child_task_ids=[70109], run_id=""
    )
    try:
        with pytest.raises(ApiError) as info:
            orch._validate_parent_task_link(
                _payload(70109, parent_task_id=70108, user_id=8)
            )
        assert "parent_user_mismatch" in info.value.message
    finally:
        orch.unregister_team_supervisor(70108)


def test_submit_task_writes_parent_to_ctx_and_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orch, "_run_heartbeat_tasks", {})
    orch.register_team_supervisor(
        parent_task_id=70110, user_id=7, child_task_ids=[70111], run_id=""
    )

    async def _noop_breadcrumb(ctx: Any) -> None:
        return None

    async def _noop_mandate(payload: Any) -> str:
        return str(AI_PYTHON_DIR)

    monkeypatch.setattr(orch, "_remember_ctx_breadcrumb", _noop_breadcrumb)
    monkeypatch.setattr(orch, "_validate_mandate", _noop_mandate)
    monkeypatch.setattr(orch, "_register_agent_workspace", lambda *a, **k: None)

    captured: dict[str, Any] = {}

    class _CaptureGraph:
        async def ainvoke(self, state: dict[str, Any], config: Any = None) -> dict[str, Any]:
            captured.update(state)
            return {"final_output": "ok"}

    monkeypatch.setattr(orch, "_get_task_graph", lambda: _CaptureGraph())
    _patch_terminal_io(monkeypatch, _FakeRedis())

    try:

        async def scenario() -> dict[str, Any]:
            result = await orch.submit_task(_payload(70111, parent_task_id=70110))
            handle = orch._task_handles.pop(70111, None)
            if handle is not None:
                await handle
            return result

        result = run(scenario())
        assert result["task_id"] == 70111
        assert captured["parent_task_id"] == 70110
    finally:
        orch.unregister_team_supervisor(70110)
        orch._task_handles.pop(70111, None)
        orch._running_tasks.pop(70111, None)


# ---------------------------------------------------------------------------
# 四、/input resume 幂等（10 分钟一次，重复返回首次结果）
# ---------------------------------------------------------------------------


def _waiting_ctx(task_id: int) -> "orch.TaskRunContext":
    ctx = _ctx(task_id)
    ctx.command_mode = "plan"  # type: ignore[assignment]
    ctx.waiting_confirmation = True
    return ctx


def test_input_resume_dedupe_same_content_and_type(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRedis()
    monkeypatch.setenv(orch.INPUT_RESUME_BACKEND_ENV, "redis")
    monkeypatch.setattr(state_module, "get_redis", lambda: fake)
    resumed: list[Any] = []

    async def _fake_resume(ctx: Any, *, decision: Any = None) -> None:
        resumed.append(decision)

    monkeypatch.setattr(orch, "_resume_task_graph", _fake_resume)
    ctx = _waiting_ctx(70201)
    orch._running_tasks[70201] = ctx

    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        first = await orch.submit_user_input(
            task_id=70201, content="确认", input_type="text"
        )
        handle = orch._task_handles.pop(70201, None)
        if handle is not None:
            await handle
        # 首次 resume 已把 waiting 置 False；重复请求必须仍返回首次结果（不 400）
        ctx.waiting_confirmation = False
        second = await orch.submit_user_input(
            task_id=70201, content="确认", input_type="text"
        )
        return first, second

    first, second = run(scenario())
    orch._running_tasks.pop(70201, None)

    assert first["status"] == "confirmed"
    assert second == first
    assert len(resumed) == 1, "同 task_id+content_hash+input_type 只能 resume 一次"


def test_input_resume_different_type_is_not_deduped(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRedis()
    monkeypatch.setenv(orch.INPUT_RESUME_BACKEND_ENV, "redis")
    monkeypatch.setattr(state_module, "get_redis", lambda: fake)
    resumed: list[Any] = []

    async def _fake_resume(ctx: Any, *, decision: Any = None) -> None:
        resumed.append(decision)

    monkeypatch.setattr(orch, "_resume_task_graph", _fake_resume)
    ctx = _waiting_ctx(70202)
    orch._running_tasks[70202] = ctx

    async def scenario() -> None:
        await orch.submit_user_input(task_id=70202, content="确认", input_type="text")
        await asyncio.sleep(0)
        ctx.waiting_confirmation = True
        await orch.submit_user_input(task_id=70202, content="确认", input_type="voice")
        await asyncio.sleep(0)

    run(scenario())
    orch._running_tasks.pop(70202, None)
    assert len(resumed) == 2


def test_input_resume_memory_fallback_and_window(monkeypatch: pytest.MonkeyPatch) -> None:
    def _redis_unavailable() -> Any:
        raise RuntimeError("redis down")

    monkeypatch.setenv(orch.INPUT_RESUME_BACKEND_ENV, "redis")
    monkeypatch.setattr(state_module, "get_redis", _redis_unavailable)
    resumed: list[Any] = []

    async def _fake_resume(ctx: Any, *, decision: Any = None) -> None:
        resumed.append(decision)

    monkeypatch.setattr(orch, "_resume_task_graph", _fake_resume)
    ctx = _waiting_ctx(70203)
    orch._running_tasks[70203] = ctx

    async def scenario() -> None:
        first = await orch.submit_user_input(task_id=70203, content="确认", input_type="text")
        await asyncio.sleep(0)
        second = await orch.submit_user_input(task_id=70203, content="确认", input_type="text")
        assert second == first
        assert len(resumed) == 1

        # 超过 10 分钟窗口：允许再次 resume
        key = orch._input_resume_key(70203, "确认", "text")
        expires_at, value = orch._INPUT_RESUME_MEMORY[key]
        orch._INPUT_RESUME_MEMORY[key] = (time.monotonic() - 1, value)
        ctx.waiting_confirmation = True
        await orch.submit_user_input(task_id=70203, content="确认", input_type="text")
        await asyncio.sleep(0)
        assert len(resumed) == 2

    run(scenario())
    orch._running_tasks.pop(70203, None)


def test_input_resume_releases_claim_on_invalid_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """非优雅拒绝（400 未等待）必须释放占位，允许用户重试。"""
    fake = _FakeRedis()
    monkeypatch.setenv(orch.INPUT_RESUME_BACKEND_ENV, "redis")
    monkeypatch.setattr(state_module, "get_redis", lambda: fake)
    ctx = _waiting_ctx(70204)
    ctx.waiting_confirmation = False
    orch._running_tasks[70204] = ctx
    try:
        with pytest.raises(ApiError):
            run(orch.submit_user_input(task_id=70204, content="确认", input_type="text"))
        assert orch._INPUT_RESUME_MEMORY == {}
    finally:
        orch._running_tasks.pop(70204, None)