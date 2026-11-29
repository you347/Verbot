"""V2-A1 审批状态机（Python 侧）确定性测试。

覆盖卡片 §4.3 / V-3 / V-4：
    · 注册先于 WS 面板；缺 policy_version / 注册失败 → 不弹面板，deny(approval_unavailable)；
    · 规范化参数 hash（键排序）稳定；回执复核 tool/args_hash/policy_version/run_id；
    · 同决定重复回执幂等、异决定 conflict、超时/不存在 404，且不重建 Future；
    · 两个并发审批独立挂起、独立回执，互不覆盖（asyncio.gather 驱动，不依赖 LLM）。
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import orchestrator
from app.schemas.common import ApiError, ErrorCode
from app.schemas.internal import TaskPermissionRequest
from app.routers.internal import submit_task_permission

TASK_ID = 9101
AGENT_ID = 7
USER_ID = 3
PANEL_TASK_ID = 9101
RUN_ID = "run-v2a1-9101"
POLICY_VERSION = "pv-v2a1"
WORKSPACE = "C:/Users/Public/VerbotDemo"


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _clear_pending_permissions(monkeypatch: pytest.MonkeyPatch) -> Any:
    """进程内审批表是模块级状态：用例前后清空，避免跨用例串扰。"""
    async def _register(**_kwargs: Any) -> None:
        return None

    async def _emit(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orchestrator, "_register_tool_permission_with_java", _register)
    monkeypatch.setattr(orchestrator, "_emit_semantic_event", _emit)
    orchestrator._pending_permissions.clear()
    yield
    orchestrator._pending_permissions.clear()


def _state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": TASK_ID,
        "agent_id": AGENT_ID,
        "user_id": USER_ID,
        "workspace_path": WORKSPACE,
        "run_id": RUN_ID,
        "mandate_policy_version": POLICY_VERSION,
        "approval_task_id": PANEL_TASK_ID,
    }
    state.update(overrides)
    return state


class _CapturePanel:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, state: dict[str, Any], **kwargs: Any) -> None:
        self.calls.append({"state": dict(state), **kwargs})


async def _wait_until(predicate: Any, timeout: float = 2.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("等待条件超时")


def _request(**overrides: Any) -> Any:
    kwargs: dict[str, Any] = {
        "state": _state(),
        "task_id": TASK_ID,
        "tool": "shell_exec",
        "args": {"command": "echo v2a1"},
        "workspace_path": WORKSPACE,
    }
    kwargs.update(overrides)
    return orchestrator._request_tool_permission(**kwargs)


def test_register_before_panel_carries_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    registered: dict[str, Any] = {}
    panel = _CapturePanel()

    async def _register(**kwargs: Any) -> None:
        order.append("register")
        registered.update(kwargs)

    async def _emit(state: dict[str, Any], **kwargs: Any) -> None:
        order.append("ws")
        await panel(state, **kwargs)

    monkeypatch.setattr(orchestrator, "_register_tool_permission_with_java", _register)
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", _emit)

    async def scenario() -> str:
        task = asyncio.ensure_future(_request(step_order=3, tool_call_id="call-3"))
        await _wait_until(lambda: bool(panel.calls))
        call = panel.calls[0]
        assert orchestrator.resolve_tool_permission(
            task_id=TASK_ID, request_id=call["request_id"], decision="allow_once"
        )
        return await task

    assert _run(scenario()) == "allow_once"
    assert order == ["register", "ws"], "必须先注册 Java，再发 WS 面板"
    assert registered["task_id"] == TASK_ID
    assert registered["approval_task_id"] == PANEL_TASK_ID
    assert registered["run_id"] == RUN_ID
    assert registered["policy_version"] == POLICY_VERSION
    assert registered["tool"] == "shell_exec"
    assert registered["step_order"] == 3
    assert registered["tool_call_id"] == "call-3"
    assert registered["args_hash"] == orchestrator._tool_args_hash({"command": "echo v2a1"})
    # WS 事件 additive 字段
    call = panel.calls[0]
    assert call["run_id"] == RUN_ID
    assert call["args_hash"] == registered["args_hash"]
    assert call["policy_version"] == POLICY_VERSION
    assert call["step_order"] == 3
    assert call["tool_call_id"] == "call-3"
    assert call["expires_at"].endswith("Z")


def test_args_hash_is_stable_across_key_order_and_utf8() -> None:
    left = {"b": "二", "a": 1}
    right = {"a": 1, "b": "二"}
    assert orchestrator._tool_args_hash(left) == orchestrator._tool_args_hash(right)
    assert len(orchestrator._tool_args_hash(left)) == 64
    assert orchestrator._tool_args_hash(left) != orchestrator._tool_args_hash({"a": 2, "b": "二"})


def test_missing_policy_version_fails_closed_without_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _CapturePanel()
    events: list[dict[str, Any]] = []

    async def _emit_panel(state: dict[str, Any], **kwargs: Any) -> None:
        await panel(state, **kwargs)

    async def _capture(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", _emit_panel)
    monkeypatch.setattr(orchestrator, "_emit_semantic_event", _capture)

    decision = _run(_request(state=_state(mandate_policy_version="")))

    assert decision == "deny"
    assert panel.calls == [], "缺少策略版本时不得弹出可批准面板"
    decided = [e for e in events if e["type"] == "permission_decided"]
    assert len(decided) == 1
    assert decided[0]["payload"]["reason"] == "approval_unavailable"
    assert orchestrator._pending_permissions == {}


def test_registration_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _CapturePanel()
    events: list[dict[str, Any]] = []

    async def _fail(**kwargs: Any) -> None:
        raise RuntimeError("java unavailable")

    async def _emit_panel(state: dict[str, Any], **kwargs: Any) -> None:
        await panel(state, **kwargs)

    async def _capture(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orchestrator, "_register_tool_permission_with_java", _fail)
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", _emit_panel)
    monkeypatch.setattr(orchestrator, "_emit_semantic_event", _capture)

    assert _run(_request()) == "deny"
    assert panel.calls == []
    decided = [e for e in events if e["type"] == "permission_decided"]
    assert decided and decided[0]["payload"]["reason"] == "approval_unavailable"
    assert orchestrator._pending_permissions == {}


def test_concurrent_requests_are_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _CapturePanel()
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", panel)

    async def scenario() -> tuple[str, str, list[dict[str, Any]]]:
        first = asyncio.ensure_future(
            _request(tool="kwey_write", args={"path": "a.md", "content": "一"})
        )
        second = asyncio.ensure_future(
            _request(tool="shell_exec", args={"command": "echo two"})
        )
        await _wait_until(lambda: len(panel.calls) == 2)
        calls = {call["tool"]: call for call in panel.calls}
        assert calls["kwey_write"]["request_id"] != calls["shell_exec"]["request_id"]

        # 先决定第二个，第一个必须仍然挂起（互不覆盖）
        status_second = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID,
            request_id=calls["shell_exec"]["request_id"],
            decision="deny",
            tool="shell_exec",
            args_hash=calls["shell_exec"]["args_hash"],
            policy_version=POLICY_VERSION,
            run_id=RUN_ID,
        )
        assert status_second == orchestrator.PermissionResolution.RESOLVED
        assert not first.done()

        status_first = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID,
            request_id=calls["kwey_write"]["request_id"],
            decision="allow_once",
            tool="kwey_write",
            args_hash=calls["kwey_write"]["args_hash"],
            policy_version=POLICY_VERSION,
            run_id=RUN_ID,
        )
        assert status_first == orchestrator.PermissionResolution.RESOLVED
        return await first, await second, panel.calls

    first_decision, second_decision, calls = _run(scenario())
    assert first_decision == "allow_once"
    assert second_decision == "deny"
    assert len(calls) == 2


def test_tampered_binding_is_rejected_and_audited(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _CapturePanel()
    events: list[dict[str, Any]] = []

    async def _capture(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", panel)
    monkeypatch.setattr(orchestrator, "_emit_semantic_event", _capture)

    async def scenario() -> tuple[str, list[Any]]:
        task = asyncio.ensure_future(_request())
        await _wait_until(lambda: bool(panel.calls))
        call = panel.calls[0]
        request_id = call["request_id"]
        correct = {
            "tool": "shell_exec",
            "args_hash": call["args_hash"],
            "policy_version": POLICY_VERSION,
            "run_id": RUN_ID,
        }
        tampered: list[Any] = []
        for field, value in (
            ("tool", "code_exec"),
            ("args_hash", "0" * 64),
            ("policy_version", "pv-forged"),
            ("run_id", "run-forged"),
        ):
            bad = dict(correct)
            bad[field] = value
            status = await orchestrator.resolve_tool_permission_checked(
                task_id=TASK_ID, request_id=request_id, decision="allow_once", **bad
            )
            tampered.append((field, status))
        entry = orchestrator._pending_permissions[(TASK_ID, request_id)]
        assert entry.decision is None, "被篡改的回执不得改变挂起状态"
        assert not entry.future.done()
        status = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID, request_id=request_id, decision="allow_once", **correct
        )
        assert status == orchestrator.PermissionResolution.RESOLVED
        return await task, tampered

    decision, tampered = _run(scenario())
    assert decision == "allow_once"
    assert all(status == orchestrator.PermissionResolution.CONFLICT for _, status in tampered)
    reasons = {
        e["payload"]["reason"]
        for e in events
        if e["type"] == "permission_decided" and e["payload"].get("decision") == "rejected"
    }
    assert {
        "tool_mismatch",
        "args_hash_mismatch",
        "policy_version_mismatch",
        "run_id_mismatch",
    } <= reasons


def test_duplicate_same_decision_idempotent_different_conflicts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = _CapturePanel()
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", panel)

    async def scenario() -> tuple[Any, Any, str]:
        task = asyncio.ensure_future(_request())
        await _wait_until(lambda: bool(panel.calls))
        call = panel.calls[0]
        kwargs = {
            "tool": "shell_exec",
            "args_hash": call["args_hash"],
            "policy_version": POLICY_VERSION,
            "run_id": RUN_ID,
        }
        first = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID, request_id=call["request_id"], decision="allow_once", **kwargs
        )
        duplicate = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID, request_id=call["request_id"], decision="allow_once", **kwargs
        )
        conflict = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID, request_id=call["request_id"], decision="deny", **kwargs
        )
        return first, duplicate, conflict, await task

    first, duplicate, conflict, decision = _run(scenario())
    assert first == orchestrator.PermissionResolution.RESOLVED
    assert duplicate == orchestrator.PermissionResolution.IDEMPOTENT
    assert conflict == orchestrator.PermissionResolution.CONFLICT
    assert decision == "allow_once", "重复/冲突回执不得二次生效"


def test_timeout_is_404_and_never_resurrects(monkeypatch: pytest.MonkeyPatch) -> None:
    panel = _CapturePanel()
    monkeypatch.setattr(orchestrator, "_emit_tool_permission_request", panel)

    async def scenario() -> tuple[str, Any, bytes]:
        monkeypatch.setattr(
            orchestrator, "settings", SimpleNamespace(tool_permission_timeout_seconds=0.05)
        )
        task = asyncio.ensure_future(_request())
        await _wait_until(lambda: bool(panel.calls))
        decision = await task
        call = panel.calls[0]
        status = await orchestrator.resolve_tool_permission_checked(
            task_id=TASK_ID,
            request_id=call["request_id"],
            decision="allow_once",
            tool="shell_exec",
            args_hash=call["args_hash"],
            policy_version=POLICY_VERSION,
            run_id=RUN_ID,
        )
        return decision, status, json.dumps(call, ensure_ascii=False).encode("utf-8")

    decision, status, _ = _run(scenario())
    assert decision == "deny", "超时仍按拒绝处理"
    assert status == orchestrator.PermissionResolution.NOT_FOUND


def test_internal_router_maps_404_and_409(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = TaskPermissionRequest(
        request_id="req-1",
        decision="allow_once",
        tool="shell_exec",
        args_hash="a" * 64,
        policy_version=POLICY_VERSION,
        run_id=RUN_ID,
    )

    async def _not_found(**kwargs: Any) -> Any:
        return orchestrator.PermissionResolution.NOT_FOUND

    monkeypatch.setattr(orchestrator, "resolve_tool_permission_checked", _not_found)
    with pytest.raises(ApiError) as excinfo:
        _run(submit_task_permission(payload, TASK_ID))
    assert excinfo.value.http_status == 404
    assert excinfo.value.code == ErrorCode.NOT_FOUND

    async def _conflict(**kwargs: Any) -> Any:
        return orchestrator.PermissionResolution.CONFLICT

    monkeypatch.setattr(orchestrator, "resolve_tool_permission_checked", _conflict)
    with pytest.raises(ApiError) as excinfo2:
        _run(submit_task_permission(payload, TASK_ID))
    assert excinfo2.value.http_status == 409
    assert excinfo2.value.code == ErrorCode.ACCOUNT_EXISTS

    async def _ok(**kwargs: Any) -> Any:
        return orchestrator.PermissionResolution.IDEMPOTENT

    monkeypatch.setattr(orchestrator, "resolve_tool_permission_checked", _ok)
    response = _run(submit_task_permission(payload, TASK_ID))
    assert response.data["resolved"] is True
    assert response.data["resolution"] == "idempotent"