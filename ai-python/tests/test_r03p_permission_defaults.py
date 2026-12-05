"""R-03P-Python：权限安全默认值（shadow → enforce / fail-closed / 审批 reason_code）。

覆盖卡 §3.2/§3.3 与 V-3/V-4/V-5（Python 代码侧）：
    · shadow 只记录 ``policy_shadow_deny`` / ``policy_shadow_ask``，返回 None 不拦截；
    · enforce 才返回决策；delegate/团队 ``require=True`` 不受 shadow 影响（必须强制）；
    · 无任务上下文高风险工具 → deny(no_context)（不再 allow_once）；
    · 超时/不可用/用户拒绝的返回值与审计事件 reason_code 可区分；
    · 回灌模型的 ToolMessage 不再把超时/不可用写成「用户拒绝」；
    · 策略触发的审批注册载荷带 ``reason_code=policy``（Java 已支持，COALESCE 保真）。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import pytest

from app.core import orchestrator as orch
from app.core.config import settings
from app.safety.permission_policy import Effect
from app.schemas.internal import SkillRef

WS = "C:/Users/Public/VerbotDemo"
TASK_ID = 9301
RUN_ID = "run-r03p-9301"
POLICY_VERSION = "pv-r03p"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def _state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": TASK_ID,
        "agent_id": 7,
        "user_id": 3,
        "workspace_path": WS,
        "run_id": RUN_ID,
        "mandate_policy_version": POLICY_VERSION,
    }
    state.update(overrides)
    return state


@pytest.fixture(autouse=True)
def _clear_pending_permissions() -> Any:
    orch._pending_permissions.clear()
    yield
    orch._pending_permissions.clear()


class _EventCapture:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event_type: str, **kwargs: Any) -> None:
        self.events.append({"type": event_type, **kwargs})

    def of_type(self, event_type: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event["type"] == event_type]


class _PanelCapture:
    """替换 WS 面板：记录参数，并可按需回执。"""

    def __init__(self, decision: Optional[str] = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._decision = decision

    async def __call__(self, state: dict[str, Any], **kwargs: Any) -> None:
        self.calls.append({"state": dict(state), **kwargs})
        if self._decision is not None:
            ok = orch.resolve_tool_permission(
                task_id=int(state["task_id"]),
                request_id=kwargs["request_id"],
                decision=self._decision,
            )
            assert ok is True


# ---------------------------------------------------------------------------
# A/B：shadow 只记录不拦截；enforce 才拦截；require 不受 shadow 影响
# ---------------------------------------------------------------------------


def test_shadow_policy_deny_is_logged_but_not_returned(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "read_only")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "shadow")

    with caplog.at_level(logging.WARNING, logger="app.core.orchestrator"):
        decision = orch._evaluate_permission_policy(
            "file_write", {"path": f"{WS}/a.txt"}, WS
        )

    assert decision is None, "shadow 必须返回 None（不拦截）"
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "policy_shadow_deny" in message
        and "tool=file_write" in message
        and "effect=deny" in message
        for message in messages
    ), messages


def test_shadow_policy_ask_is_logged_but_not_returned(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "shadow")

    with caplog.at_level(logging.WARNING, logger="app.core.orchestrator"):
        decision = orch._evaluate_permission_policy(
            "file_write", {"path": "C:/outside/a.txt"}, WS
        )

    assert decision is None
    assert any(
        "policy_shadow_ask" in record.getMessage() for record in caplog.records
    )


def test_enforce_policy_deny_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "read_only")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "enforce")

    decision = orch._evaluate_permission_policy(
        "file_write", {"path": f"{WS}/a.txt"}, WS
    )

    assert decision is not None
    assert decision.effect is Effect.DENY


def test_delegate_require_ignores_shadow(monkeypatch: pytest.MonkeyPatch) -> None:
    """delegate/团队（require=True）在 shadow 下仍必须强制（团队安全不能 shadow）。"""
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "shadow")

    decision = orch._evaluate_permission_policy(
        "file_write",
        {"path": f"{WS}/a.txt"},
        WS,
        child_mode="read_only",
        require=True,
    )

    assert decision is not None
    assert decision.effect is Effect.DENY


def test_top_level_task_mode_is_authoritative(monkeypatch: pytest.MonkeyPatch) -> None:
    """新建任务显式选择的完全访问直接生效（父全局仍是 workspace_write）。"""
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "enforce")

    decision = orch._evaluate_permission_policy(
        "file_write",
        {"path": "C:/outside/a.txt"},
        WS,
        child_mode="danger_full_access",
        authoritative_mode=True,
        require=True,
    )

    assert decision is not None
    assert decision.effect is Effect.ALLOW


def test_team_child_mode_cannot_widen(monkeypatch: pytest.MonkeyPatch) -> None:
    """团队成员即使请求完全访问也仍按 min(父, 子) 收紧。"""
    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "enforce")

    decision = orch._evaluate_permission_policy(
        "file_write",
        {"path": "C:/outside/a.txt"},
        WS,
        child_mode="danger_full_access",
        authoritative_mode=False,
        require=True,
    )

    assert decision is not None
    assert decision.effect is Effect.ASK


# ---------------------------------------------------------------------------
# C：无任务上下文 → deny(no_context)（fail-closed）
# ---------------------------------------------------------------------------


def test_no_context_request_denies_with_no_context_code() -> None:
    outcome = run(
        orch._request_tool_permission(
            state=None,
            task_id=None,
            tool="shell_exec",
            args={"command": "whoami"},
            workspace_path=WS,
        )
    )
    assert outcome == "deny"
    assert outcome.reason_code == "no_context"
    assert orch._pending_permissions == {}


def test_no_context_high_risk_tool_not_executed_and_message_readable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """V-3：无任务上下文的高风险工具不再 allow_once，ToolMessage 说明 no_context。"""
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _agent_config,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )
    from app.tools.base import ToolResult
    from app.tools.registry import ToolRegistry, ToolSpec

    spy = _SpyHandler(
        result=ToolResult(tool="kwey_write", ok=True, data={}, message="ok", elapsed_ms=1)
    )
    registry = ToolRegistry(
        (
            ToolSpec(
                code="kwey_write",
                name="Kwey 写入",
                description="写入 Kwey 知识库。",
                category="knowledge",
                phase="P1",
                parameters={"path": "路径", "content": "内容"},
                handler=spy,
            ),
        )
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    model = _FakeChatModel(
        [
            _ai_tool_call("kwey_write", {"path": "a.md", "content": "x"}),
            _ai_text("已改用其他方式"),
        ]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    monkeypatch.setattr(settings, "tool_permission_enabled", True)

    text = run(
        orch._call_llm_for_reply(
            _agent_config(
                skills=[SkillRef(id=9, skill_code="kwey_write", name="Kwey 写入")]
            ),
            [],
            workspace_path=WS,
            agent_id=1,
            task_id=None,
            state=None,
        )
    )

    assert text == "已改用其他方式"
    assert spy.calls == [], "无任务上下文不得执行高风险工具"
    tool_messages = [
        str(message.content)
        for message in model.seen_messages[-1]
        if getattr(message, "type", "") == "tool"
    ]
    assert tool_messages, "拒绝后必须回灌 ToolMessage"
    assert any("no_context" in content for content in tool_messages)
    assert all("用户拒绝" not in content for content in tool_messages)


# ---------------------------------------------------------------------------
# D/E：审批结果 reason_code 与回灌文案（user / timeout / unavailable）
# ---------------------------------------------------------------------------


def test_timeout_outcome_reason_code_and_event(monkeypatch: pytest.MonkeyPatch) -> None:
    events = _EventCapture()

    async def _noop_panel(state: dict[str, Any], **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_semantic_event", events)
    monkeypatch.setattr(orch, "_emit_tool_permission_request", _noop_panel)
    monkeypatch.setattr(orch.settings, "tool_permission_timeout_seconds", 0.01)

    outcome = run(
        orch._request_tool_permission(
            state=_state(),
            task_id=TASK_ID,
            tool="shell_exec",
            args={"command": "echo r03p"},
            workspace_path=WS,
        )
    )

    assert outcome == "deny", "主决策保持 deny（超时按拒绝）"
    assert outcome.reason_code == "timeout"
    decided = events.of_type("permission_decided")
    assert len(decided) == 1
    assert decided[0]["payload"]["decision"] == "timeout"
    assert decided[0]["payload"]["reason_code"] == "timeout"


def test_user_deny_outcome_reason_code_and_event(monkeypatch: pytest.MonkeyPatch) -> None:
    events = _EventCapture()
    monkeypatch.setattr(orch, "_emit_semantic_event", events)
    monkeypatch.setattr(orch, "_emit_tool_permission_request", _PanelCapture("deny"))

    outcome = run(
        orch._request_tool_permission(
            state=_state(),
            task_id=TASK_ID,
            tool="shell_exec",
            args={"command": "echo r03p"},
            workspace_path=WS,
        )
    )

    assert outcome == "deny"
    assert outcome.reason_code == "user"
    decided = events.of_type("permission_decided")
    assert decided[0]["payload"]["reason_code"] == "user"
    assert decided[0]["payload"]["reason"] == "user_denied"


def test_missing_policy_version_reason_code_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _EventCapture()
    panel = _PanelCapture()
    monkeypatch.setattr(orch, "_emit_semantic_event", events)
    monkeypatch.setattr(orch, "_emit_tool_permission_request", panel)

    outcome = run(
        orch._request_tool_permission(
            state=_state(mandate_policy_version=""),
            task_id=TASK_ID,
            tool="shell_exec",
            args={"command": "echo r03p"},
            workspace_path=WS,
        )
    )

    assert outcome == "deny"
    assert outcome.reason_code == "unavailable"
    assert panel.calls == [], "缺策略版本不得弹可批准面板"
    decided = events.of_type("permission_decided")
    assert decided[0]["payload"]["reason"] == "approval_unavailable"
    assert decided[0]["payload"]["reason_code"] == "unavailable"


def test_registration_failure_reason_code_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _EventCapture()

    async def _fail(**kwargs: Any) -> None:
        raise RuntimeError("java unavailable")

    async def _noop_panel(state: dict[str, Any], **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_register_tool_permission_with_java", _fail)
    monkeypatch.setattr(orch, "_emit_semantic_event", events)
    monkeypatch.setattr(orch, "_emit_tool_permission_request", _noop_panel)

    outcome = run(
        orch._request_tool_permission(
            state=_state(),
            task_id=TASK_ID,
            tool="shell_exec",
            args={"command": "echo r03p"},
            workspace_path=WS,
        )
    )

    assert outcome == "deny"
    assert outcome.reason_code == "unavailable"
    assert events.of_type("permission_decided")[0]["payload"]["reason_code"] == "unavailable"


def test_policy_ask_registration_carries_reason_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered: dict[str, Any] = {}
    events = _EventCapture()

    async def _register(**kwargs: Any) -> None:
        registered.update(kwargs)

    monkeypatch.setattr(orch, "_register_tool_permission_with_java", _register)
    monkeypatch.setattr(orch, "_emit_semantic_event", events)
    monkeypatch.setattr(orch, "_emit_tool_permission_request", _PanelCapture("allow_once"))

    outcome = run(
        orch._request_tool_permission(
            state=_state(),
            task_id=TASK_ID,
            tool="shell_exec",
            args={"command": "echo r03p"},
            workspace_path=WS,
            reason_code="policy",
        )
    )

    assert outcome == "allow_once"
    assert registered["reason_code"] == "policy"
    requested = events.of_type("permission_requested")
    assert requested[0]["payload"]["reason_code"] == "policy"


@pytest.mark.parametrize(
    ("tool", "args", "expect_policy"),
    [
        # 纯策略触发（file_write 工作区外）：注册原因码 policy。
        ("file_write", {"path": "C:/outside/r03p-policy.txt", "content": "x"}, True),
        # 高风险工具本身就要审批：不得用 policy 顶掉后续 user/timeout（V-5）。
        ("kwey_write", {"path": "a.md", "content": "x"}, False),
    ],
)
def test_policy_reason_code_only_for_pure_policy_ask(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
    tool: str,
    args: dict[str, Any],
    expect_policy: bool,
) -> None:
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _execute_state,
        _agent_config,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )
    from app.tools.base import ToolResult
    from app.tools.registry import ToolRegistry, ToolSpec

    monkeypatch.setattr(settings, "ag_permission_enabled", True)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    monkeypatch.setattr(settings, "ag_permission_enforce_mode", "enforce")
    monkeypatch.setattr(settings, "tool_permission_enabled", True)
    # 策略根必须是绝对路径：工作区用临时目录，产出目录也用临时目录（避免 relative root）。
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "output").mkdir()
    monkeypatch.setattr(settings, "sandbox_output_dir", str(tmp_path / "output"))

    registered: dict[str, Any] = {}

    async def _register(**kwargs: Any) -> None:
        registered.update(kwargs)

    monkeypatch.setattr(orch, "_register_tool_permission_with_java", _register)
    monkeypatch.setattr(orch, "_emit_tool_permission_request", _PanelCapture("allow_once"))

    spy = _SpyHandler(
        result=ToolResult(tool=tool, ok=True, data={}, message="ok", elapsed_ms=1)
    )
    spec = ToolSpec(
        code=tool,
        name=tool,
        description=tool,
        category="file" if tool == "file_write" else "knowledge",
        phase="P1",
        parameters={"path": "路径", "content": "内容"},
        handler=spy,
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry((spec,)))
    model = _FakeChatModel([_ai_tool_call(tool, args), _ai_text("已处理")])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )

    state = _execute_state(
        _agent_config(skills=[SkillRef(id=9, skill_code=tool, name=tool)])
    )
    state["workspace_path"] = str(workspace)
    # V2-A1：审批注册要求绑定策略版本与 run_id（缺失会 fail-closed 为 unavailable）。
    state["mandate_policy_version"] = "pv-r03p"
    state["run_id"] = "run-r03p"
    run(orch.execute_node(state))

    assert registered, "审批必须先注册 Java"
    if expect_policy:
        assert registered.get("reason_code") == "policy"
    else:
        assert "reason_code" not in registered


def test_plain_deny_stub_still_means_user(monkeypatch: pytest.MonkeyPatch) -> None:
    """旧测试桩返回普通字符串 deny 时，回灌文案保持「用户拒绝」（兼容语义）。"""

    async def _deny(**kwargs: Any) -> str:
        return "deny"

    monkeypatch.setattr(orch, "_request_tool_permission", _deny)
    message, event_code = _deny_feedback_for(monkeypatch)
    assert "用户拒绝" in message
    assert event_code == "approval_denied"


@pytest.mark.parametrize(
    ("reason_code", "expected_token", "forbidden_token", "event_code"),
    [
        ("timeout", "timeout", "用户拒绝", "approval_timeout"),
        ("unavailable", "unavailable", "用户拒绝", "approval_unavailable"),
        ("no_context", "no_context", "用户拒绝", "no_context"),
    ],
)
def test_non_user_deny_feedback_is_not_user_denial(
    monkeypatch: pytest.MonkeyPatch,
    reason_code: str,
    expected_token: str,
    forbidden_token: str,
    event_code: str,
) -> None:
    async def _deny(**kwargs: Any) -> orch.PermissionOutcome:
        return orch.PermissionOutcome("deny", reason_code=reason_code)

    monkeypatch.setattr(orch, "_request_tool_permission", _deny)
    message, blocked_code = _deny_feedback_for(monkeypatch)
    assert expected_token in message
    assert forbidden_token not in message
    assert blocked_code == event_code


def _deny_feedback_for(
    monkeypatch: pytest.MonkeyPatch, *, tool: str = "kwey_write"
) -> tuple[str, str]:
    """跑一次带任务上下文的工具循环，返回 (回灌 ToolMessage, blocked reason_code)。"""
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _execute_state,
        _agent_config,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )
    from app.tools.base import ToolResult
    from app.tools.registry import ToolRegistry, ToolSpec

    spy = _SpyHandler(
        result=ToolResult(tool=tool, ok=True, data={}, message="ok", elapsed_ms=1)
    )
    spec = ToolSpec(
        code=tool,
        name=tool,
        description=tool,
        category="knowledge",
        phase="P1",
        parameters={"path": "路径", "content": "内容"},
        handler=spy,
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry((spec,)))
    model = _FakeChatModel(
        [_ai_tool_call(tool, {"path": "a.md", "content": "x"}), _ai_text("已改用其他方式")]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    monkeypatch.setattr(settings, "tool_permission_enabled", True)
    blocked_events: list[dict[str, Any]] = []

    async def _capture_blocked(event_type: str, **kwargs: Any) -> None:
        blocked_events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_tool_call_event", _capture_blocked)

    state = _execute_state(
        _agent_config(skills=[SkillRef(id=9, skill_code=tool, name=tool)])
    )
    out = run(orch.execute_node(state))
    assert out is not None
    assert spy.calls == [], "审批未通过不得执行 handler"
    tool_messages = [
        str(message.content)
        for message in model.seen_messages[-1]
        if getattr(message, "type", "") == "tool"
    ]
    assert tool_messages
    codes = [
        event.get("reason_code")
        for event in blocked_events
        if event["type"] == "tool_call_blocked"
    ]
    return tool_messages[0], (codes[0] if codes else "")


# ---------------------------------------------------------------------------
# E：JavaCallbackClient 注册载荷 additive reason_code
# ---------------------------------------------------------------------------


def test_java_callback_register_body_includes_reason_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.java_callback import JavaCallbackClient

    client = JavaCallbackClient("http://127.0.0.1:1", max_attempts=1)
    captured: list[dict[str, Any]] = []

    async def _fake_request(
        method: str, path: str, *, json_body: Optional[dict[str, Any]] = None, **kwargs: Any
    ) -> dict[str, Any]:
        captured.append(dict(json_body or {}))
        return {}

    monkeypatch.setattr(client, "_request", _fake_request)

    base = dict(
        task_id=1,
        approval_task_id=1,
        request_id="req-r03p",
        user_id=1,
        agent_id=1,
        run_id="run-1",
        tool="shell_exec",
        risk="exec",
        args={"command": "x"},
        args_hash="h" * 64,
        policy_version="pv",
    )
    run(client.register_tool_permission(**base, reason_code="policy"))
    run(client.register_tool_permission(**base))

    assert captured[0]["reason_code"] == "policy"
    assert "reason_code" not in captured[1], "未提供原因码时不得伪造字段"