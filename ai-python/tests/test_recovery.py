"""H3-02 恢复：checkpoint 短视图 + waiting_input 重挂（fake graph/ctx）。

全部外部副作用（checkpoint、面包屑、心跳、WS、Java 回调）用 fake/monkeypatch，
**不需要**真实 LLM / Redis / MySQL / 真图。验证语义而非 E2E。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import orchestrator, recovery
from app.schemas.common import ApiError
from app.schemas.internal import AgentConfig

TASK_ID = 42
SOURCE_RUN = "11111111-1111-4111-8111-111111111111"
TARGET_RUN = "22222222-2222-4222-8222-222222222222"
RECOVERY_ID = "44444444-4444-4444-8444-444444444444"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _plan_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "task_id": TASK_ID,
        "plan_steps": [{"order": 1, "description": "读取文件", "tool": "file_read"}],
        "plan_hash": "abc123",
        "plan_version": 2,
        "plan_revision": 0,
        "ask": "是否确认执行该计划？",
    }
    payload.update(overrides)
    return payload


def _clarify_payload() -> dict[str, Any]:
    return {
        "cardId": f"clarify-{TASK_ID}-1",
        "round": 1,
        "slots": ["target"],
        "questions": [{"slot": "target", "question": "目标文件？"}],
        "resumeToken": "tok-1",
        "allowOther": True,
        "defaultIfSkipped": {},
        "status": "awaiting_input",
    }


def _snapshot(
    payloads: tuple[Any, ...] = (),
    *,
    nodes: tuple[str, ...] = ("await_confirmation",),
    next_: tuple[str, ...] = (),
    values: dict[str, Any] | None = None,
    created_at: str | None = "2026-12-01T00:00:00Z",
) -> Any:
    tasks = tuple(
        SimpleNamespace(name=name, interrupts=tuple(_interrupt(p) for p in payloads))
        for name in nodes
    )
    return SimpleNamespace(
        values={"task_id": TASK_ID} if values is None else values,
        next=next_,
        created_at=created_at,
        tasks=tasks,
        interrupts=tuple(_interrupt(p) for p in payloads),
    )


def _interrupt(payload: Any) -> Any:
    return SimpleNamespace(value=payload)


class FakeGraph:
    """只实现 aget_state；若误调 ainvoke/Command 会直接 AttributeError。"""

    def __init__(self, snapshot: Any) -> None:
        self.snapshot = snapshot
        self.config: dict[str, Any] | None = None
        self.updates: list[dict[str, Any]] = []

    async def aget_state(self, config: dict[str, Any]) -> Any:
        self.config = config
        return self.snapshot

    async def aupdate_state(self, config: dict[str, Any], values: dict[str, Any]) -> Any:
        self.config = config
        self.updates.append(dict(values))
        return config


def _ctx(run_id: str = SOURCE_RUN) -> orchestrator.TaskRunContext:
    return orchestrator.TaskRunContext(
        task_id=TASK_ID,
        agent_id=3,
        user_id=1,
        command_mode="plan",
        workspace_path="/tmp",
        input_text="x",
        agent_config=AgentConfig(id=3, name="fake-agent"),
        session_id="sess-1",
        run_id=run_id,
    )


# ---------------------------------------------------------------------------
# checkpoint_view
# ---------------------------------------------------------------------------


def test_checkpoint_view_plan_waiting_input() -> None:
    graph = FakeGraph(_snapshot((_plan_payload(),), next_=("await_confirmation",)))
    data = _run(recovery.checkpoint_view(TASK_ID, SOURCE_RUN, graph=graph,
                                         restore_ctx=_no_ctx))
    assert data["state"] == "waiting_input"
    assert data["interrupts"] == 1
    assert data["boundary"] == "waiting_input"
    assert data["unknown_tool"] is False
    assert data["unfinished_non_idempotent_write"] is False
    assert graph.config["configurable"]["thread_id"] == f"task:{TASK_ID}"


def test_checkpoint_view_clarify_waiting_input() -> None:
    graph = FakeGraph(_snapshot((_clarify_payload(),), nodes=("clarify",)))
    data = _run(recovery.checkpoint_view(TASK_ID, SOURCE_RUN, graph=graph,
                                         restore_ctx=_no_ctx))
    assert data["state"] == "waiting_input"
    assert data["boundary"] == "waiting_input"
    assert data["interrupts"] == 1


def test_checkpoint_view_zero_interrupt_done_is_clean() -> None:
    graph = FakeGraph(_snapshot((), nodes=(), values={"task_id": TASK_ID,
                                                      "final_output": "ok"}))
    data = _run(recovery.checkpoint_view(TASK_ID, SOURCE_RUN, graph=graph,
                                         restore_ctx=_no_ctx))
    assert data["state"] == "done"
    assert data["interrupts"] == 0
    assert data["boundary"] == "clean"
    assert data["unknown_tool"] is False


def test_checkpoint_view_two_interrupts_is_dirty_fail_closed() -> None:
    graph = FakeGraph(_snapshot((_plan_payload(), _clarify_payload())))
    data = _run(recovery.checkpoint_view(TASK_ID, SOURCE_RUN, graph=graph,
                                         restore_ctx=_no_ctx))
    assert data["interrupts"] == 2
    assert data["boundary"] == "dirty"
    assert data["unknown_tool"] is True
    assert data["unfinished_non_idempotent_write"] is True


def test_checkpoint_view_unsupported_single_interrupt_is_unknown() -> None:
    graph = FakeGraph(_snapshot(({"permission": "ask"},), nodes=("execute",)))
    data = _run(recovery.checkpoint_view(TASK_ID, SOURCE_RUN, graph=graph,
                                         restore_ctx=_no_ctx))
    assert data["interrupts"] == 1
    assert data["boundary"] == "unknown"
    assert data["unknown_tool"] is True


def test_checkpoint_view_missing_checkpoint_404() -> None:
    graph = FakeGraph(SimpleNamespace(values={}, next=(), created_at=None,
                                      tasks=(), interrupts=()))
    with pytest.raises(ApiError) as exc:
        _run(recovery.checkpoint_view(TASK_ID, SOURCE_RUN, graph=graph,
                                      restore_ctx=_no_ctx))
    assert exc.value.http_status == 404


def test_checkpoint_view_invalid_task_id() -> None:
    with pytest.raises(ApiError) as exc:
        _run(recovery.checkpoint_view(0, SOURCE_RUN, graph=FakeGraph(_snapshot()),
                                      restore_ctx=_no_ctx))
    assert exc.value.http_status == 400


async def _no_ctx(task_id: int) -> None:
    return None


# ---------------------------------------------------------------------------
# rehang
# ---------------------------------------------------------------------------


def _patch_runtime(monkeypatch: pytest.MonkeyPatch, calls: dict[str, Any]) -> None:
    async def remember(ctx: Any) -> None:
        calls.setdefault("breadcrumbs", []).append(ctx.run_id)

    def heartbeat(ctx: Any) -> None:
        calls["heartbeat_run"] = ctx.run_id

    async def emit_plan_review(state: Any, steps: Any, **kwargs: Any) -> None:
        calls["plan_review"] = {"steps": steps, **kwargs}

    async def park(ctx: Any, payload: Any) -> None:
        calls["park"] = {"plan_hash": payload.get("plan_hash")}
        ctx.waiting_confirmation = True

    async def emit_message(state: Any, *, role: str, content: str,
                           metadata: Any = None) -> None:
        calls["message"] = {"role": role, "content": content, "metadata": metadata}

    async def mark_waiting(ctx: Any) -> None:
        calls["mark_waiting"] = ctx.run_id

    async def emit_recovered(task_id: int, recovery_id: str, target_run_id: str,
                             kind: str) -> bool:
        calls["recovered"] = {
            "task_id": task_id,
            "recovery_id": recovery_id,
            "target_run_id": target_run_id,
            "kind": kind,
        }
        return True

    monkeypatch.setattr(orchestrator, "_running_tasks", {})
    monkeypatch.setattr(recovery, "_emit_recovered", emit_recovered)
    monkeypatch.setattr(orchestrator, "_remember_ctx_breadcrumb", remember)
    monkeypatch.setattr(orchestrator, "_start_run_heartbeat", heartbeat)
    monkeypatch.setattr(orchestrator, "_emit_plan_review", emit_plan_review)
    monkeypatch.setattr(orchestrator, "_park_for_plan_confirmation", park)
    monkeypatch.setattr(orchestrator, "_emit_conversation_message", emit_message)
    monkeypatch.setattr(recovery, "_mark_waiting_input", mark_waiting)


def _restore_ctx_factory(ctx: Any):
    async def restore(task_id: int) -> Any:
        return ctx

    return restore


def test_rehang_plan_switches_run_and_reemits(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    ctx = _ctx()
    graph = FakeGraph(_snapshot((_plan_payload(),), next_=("await_confirmation",)))

    data = _run(recovery.rehang(
        TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
        recovery.POLICY_WAITING_INPUT_REHANG,
        graph=graph, restore_ctx=_restore_ctx_factory(ctx),
    ))

    assert ctx.run_id == TARGET_RUN, "ctx.run_id 必须切到 target"
    assert calls["breadcrumbs"] == [TARGET_RUN], "写回面包屑的是 target run"
    assert calls["heartbeat_run"] == TARGET_RUN, "心跳按 target run 启动"
    assert calls["plan_review"]["steps"][0]["tool"] == "file_read"
    assert calls["plan_review"]["plan_hash"] == "abc123"
    assert calls["park"]["plan_hash"] == "abc123"
    assert data["kind"] == "plan"
    assert data["status"] == "waiting_input"
    assert data["target_run_id"] == TARGET_RUN
    assert "message" not in calls, "plan 重挂不重发 clarify 卡"
    assert graph.updates == [{"run_id": TARGET_RUN}], "checkpoint run_id 必须重绑到 target"
    assert calls["recovered"] == {
        "task_id": TASK_ID,
        "recovery_id": RECOVERY_ID,
        "target_run_id": TARGET_RUN,
        "kind": "plan",
    }, "成功重挂后上报 run_recovered（target run）"


def test_rehang_clarify_reemits_card_bypassing_dedupe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    ctx = _ctx()
    card = _clarify_payload()
    graph = FakeGraph(_snapshot((card,), nodes=("clarify",), next_=("clarify",)))

    data = _run(recovery.rehang(
        TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
        recovery.POLICY_WAITING_INPUT_REHANG,
        graph=graph, restore_ctx=_restore_ctx_factory(ctx),
    ))

    assert ctx.waiting_clarify is True
    assert ctx.run_id == TARGET_RUN
    assert calls["message"]["role"] == "assistant"
    assert calls["message"]["metadata"]["clarify"]["resumeToken"] == "tok-1"
    assert calls["mark_waiting"] == TARGET_RUN
    assert data["kind"] == "clarify"
    assert "plan_review" not in calls
    assert calls["recovered"]["kind"] == "clarify"
    assert calls["recovered"]["recovery_id"] == RECOVERY_ID


def test_rehang_rejects_invalid_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    with pytest.raises(ApiError) as exc:
        _run(recovery.rehang(TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
                             "effect_resume", graph=FakeGraph(_snapshot()),
                             restore_ctx=_restore_ctx_factory(_ctx())))
    assert exc.value.http_status == 400
    assert "breadcrumbs" not in calls, "非法策略不得写面包屑"


def test_rehang_rejects_same_source_target(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    with pytest.raises(ApiError) as exc:
        _run(recovery.rehang(TASK_ID, SOURCE_RUN, SOURCE_RUN, RECOVERY_ID,
                             recovery.POLICY_WAITING_INPUT_REHANG,
                             graph=FakeGraph(_snapshot()),
                             restore_ctx=_restore_ctx_factory(_ctx())))
    assert exc.value.http_status == 400


def test_rehang_without_breadcrumb_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    with pytest.raises(ApiError) as exc:
        _run(recovery.rehang(TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
                             recovery.POLICY_WAITING_INPUT_REHANG,
                             graph=FakeGraph(_snapshot((_plan_payload(),))),
                             restore_ctx=_restore_ctx_factory(None)))
    assert exc.value.http_status == 409
    assert "breadcrumbs" not in calls


def test_rehang_rejects_zero_or_two_interrupts(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    for snapshot in (_snapshot((), nodes=(), values={"task_id": TASK_ID}),
                     _snapshot((_plan_payload(), _clarify_payload()))):
        with pytest.raises(ApiError) as exc:
            _run(recovery.rehang(TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
                                 recovery.POLICY_WAITING_INPUT_REHANG,
                                 graph=FakeGraph(snapshot),
                                 restore_ctx=_restore_ctx_factory(_ctx())))
        assert exc.value.http_status == 409
    assert "plan_review" not in calls and "message" not in calls


def test_rehang_rejects_unsupported_interrupt(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}
    _patch_runtime(monkeypatch, calls)
    with pytest.raises(ApiError) as exc:
        _run(recovery.rehang(TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
                             recovery.POLICY_WAITING_INPUT_REHANG,
                             graph=FakeGraph(_snapshot(({"permission": "ask"},),
                                                       nodes=("execute",))),
                             restore_ctx=_restore_ctx_factory(_ctx())))
    assert exc.value.http_status == 409
    assert "plan_review" not in calls and "message" not in calls


def test_emit_recovered_uses_canonical_key_and_short_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import semantic_events

    captured: dict[str, Any] = {}

    async def fake_emit(**kwargs: Any) -> bool:
        captured.update(kwargs)
        return True

    monkeypatch.setattr(semantic_events, "emit", fake_emit)
    ok = _run(recovery._emit_recovered(TASK_ID, RECOVERY_ID, TARGET_RUN, "plan"))

    assert ok is True
    assert captured["event_type"] == "run_recovered"
    assert captured["task_id"] == TASK_ID
    assert captured["run_id"] == TARGET_RUN
    assert captured["semantic_key"] == (
        f"task:{TASK_ID}:run:{TARGET_RUN}:recovered:{RECOVERY_ID}"
    )
    assert captured["payload"] == {"recovery_id": RECOVERY_ID, "divergences": []}


def test_emit_recovered_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import semantic_events

    async def boom(**kwargs: Any) -> bool:
        raise RuntimeError("java callback down")

    monkeypatch.setattr(semantic_events, "emit", boom)
    assert _run(recovery._emit_recovered(TASK_ID, RECOVERY_ID, TARGET_RUN, "plan")) is False