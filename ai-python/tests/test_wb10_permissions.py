"""WB-10 / D7 子 Agent 权限收紧单测（只收紧 + 审计）。

覆盖：
- 有效工具交集（父 mandate ∩ 子技能 ∩ allowlist）在 Python 执行前二次复核；
- 权限模式 min（auto→workspace_write，父更严时子不得放宽）；
- 子 run 的 ask 走父任务（leader）许可通道；子任务 id 不能自我批准；
- headless（无审批人）ask → deny(no_approver)；
- permission_requested/decided 审计带 task/agent/run/request/decision/reason，
  不存命令原文；
- 旧路径（flag off / 无 delegate_child 标记）零差异。

纪律：不触网、不写真实 DB；Java 回调与 WS 用进程内替身，LLM 用脚本化模型。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.schemas.common import ApiError  # noqa: E402
from app.schemas.internal import AgentConfig, ToolRef  # noqa: E402
from app.services import semantic_events  # noqa: E402
from app.tools.base import ToolResult  # noqa: E402
from app.tools.delegate_tool import delegate  # noqa: E402
from app.tools import delegate_context  # noqa: E402
from app.tools.registry import ToolRegistry, ToolSpec  # noqa: E402


def run(coro):
    return asyncio.run(coro)


#: 策略层要求绝对工作区根（生产由 Java 下发绝对路径；测试用仓库目录）。
WORKSPACE = str(Path(__file__).resolve().parents[1])


# ---------------------------------------------------------------------------
# 测试替身 / 夹具
# ---------------------------------------------------------------------------


class _FakeJavaClient:
    def __init__(self, delegate_response: Optional[dict[str, Any]] = None) -> None:
        self.delegate_response = delegate_response or {}
        self.delegate_calls: list[tuple[int, dict[str, Any]]] = []
        self.status_calls: list[tuple[int, dict[str, Any]]] = []

    async def delegate_subtask(self, parent_task_id: int, payload: dict[str, Any]):
        self.delegate_calls.append((parent_task_id, payload))
        return self.delegate_response

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}


class _FakeConnectionManager:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send_to_user(self, user_id: int, event: dict[str, Any]) -> None:
        self.events.append(event)


def _patch_java(monkeypatch: pytest.MonkeyPatch, client: _FakeJavaClient) -> None:
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: client)


def _patch_ws(monkeypatch: pytest.MonkeyPatch) -> _FakeConnectionManager:
    manager = _FakeConnectionManager()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)
    return manager


def _agent_config(*, agent_id: int = 7, tools: Optional[list[str]] = None) -> AgentConfig:
    return AgentConfig(
        id=agent_id,
        name="子Agent",
        system_prompt="你是子 Agent。",
        max_turns=2,
        temperature=0.1,
        tools=[ToolRef(id=i + 1, tool_code=code, name=code)
                for i, code in enumerate(tools or [])],
    )


def _child_state(**overrides: Any) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": 9001,
        "agent_id": 7,
        "user_id": 3,
        "session_id": "",
        "command_mode": "goal",
        "agent_config": _agent_config(tools=["file_read", "file_write", "kwey_write"]),
        "input_text": "子任务说明",
        "workspace_path": WORKSPACE,
        "conversation_history": [],
        "final_output": "",
        "context_isolated": True,
        "delegate_child": True,
        "approval_task_id": 8001,
        "interactive": True,
        "permission_mode": "workspace_write",
        "tool_allowlist": ["file_read"],
        "run_id": "run-9001",
        # V2-A1：审批绑定父 mandate 的策略版本；缺失会 fail-closed。
        "mandate_policy_version": "pv-wb10",
    }
    state.update(overrides)
    return state


def _mandate(tools: Optional[list[str]] = None, workspace_path: str = "ws") -> dict[str, Any]:
    return {
        "mandate_id": 77,
        "policy_version": "pv-wb10",
        "allowed_tools": list(tools or ["file_read"]),
        "workspace_path": workspace_path,
    }


class _ScriptedModel:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls = 0

    def bind_tools(self, schemas: list[dict[str, Any]]):
        return self

    async def ainvoke(self, messages: list[Any]):
        index = min(self.calls, len(self.replies) - 1)
        self.calls += 1
        return self.replies[index]


# ---------------------------------------------------------------------------
# 有效工具交集 / 子 Mandate 复核
# ---------------------------------------------------------------------------


def test_mandate_validation_matrix() -> None:
    validate = orch._validate_delegate_child_mandate

    with pytest.raises(ApiError):
        validate(mandate=None, tool_allowlist=["file_read"], workspace_path="ws")
    with pytest.raises(ApiError):
        validate(mandate={"mandate_id": 1, "policy_version": "pv", "allowed_tools": [],
                          "workspace_path": "ws"},
                 tool_allowlist=["file_read"], workspace_path="ws")
    with pytest.raises(ApiError):
        validate(mandate={"mandate_id": 1, "policy_version": "pv", "allowed_tools": ["*"],
                          "workspace_path": "ws"},
                 tool_allowlist=["file_read"], workspace_path="ws")
    with pytest.raises(ApiError):
        validate(mandate=_mandate(["file_read"], workspace_path="other"),
                 tool_allowlist=["file_read"], workspace_path="ws")
    with pytest.raises(ApiError):
        validate(mandate={"mandate_id": 1, "policy_version": "",
                          "allowed_tools": ["file_read"], "workspace_path": "ws"},
                 tool_allowlist=["file_read"], workspace_path="ws")
    with pytest.raises(ApiError):
        # 交集为空（permission_widening 语义，fail-closed）
        validate(mandate=_mandate(["file_read"]),
                 tool_allowlist=["web_search"], workspace_path="ws")
    assert validate(mandate=_mandate(["file_read", "file_write"]),
                    tool_allowlist=["file_write"], workspace_path="ws") == ["file_write"]


def test_run_delegate_child_rejects_empty_tool_intersection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)

    with pytest.raises(ApiError):
        run(orch.run_delegate_child(
            agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
            prompt="x",
            agent_config_payload={"id": 7, "name": "子Agent", "skills": []},
            workspace_path="ws", user_id=3,
            tool_allowlist=["web_search"], mandate=_mandate(["file_read"]),
        ))
    assert client.status_calls and client.status_calls[0][0] == 9001
    assert client.status_calls[0][1]["status"] == "error"


def test_run_delegate_child_passes_effective_tools_mode_and_leader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_supervisor(**kwargs):
        captured.update(kwargs)
        return {
            "subtasks": [{"task_id": 9001, "status": "done", "result": "ok"}],
            "reports": [{"task_id": 9001, "status": "done", "summary": "ok"}],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")

    result = run(orch.run_delegate_child(
        agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
        prompt="x",
        agent_config_payload={"id": 7, "name": "子Agent", "skills": []},
        workspace_path="ws", user_id=3,
        tool_allowlist=["file_write", "web_search"],
        mandate=_mandate(["file_read", "file_write"]),
        permission_mode="danger_full_access",
        interactive=False,
    ))
    assert captured["tool_allowlist"] == ["file_write"]
    assert captured["permission_mode"] == "workspace_write"
    assert captured["delegate_child"] is True
    assert captured["approval_task_id"] == 8001
    assert captured["interactive"] is False
    assert result["effective_tools"] == ["file_write"]
    assert result["permission_mode"] == "workspace_write"


def test_strict_allowlist_empty_blocks_all_tools() -> None:
    def _spec(code: str) -> ToolSpec:
        return ToolSpec(code=code, name=code, description=code, category="file",
                        phase="P1", parameters={"path": "p"})

    registry = ToolRegistry((_spec("file_read"), _spec("file_write")))
    cfg = _agent_config(tools=["file_read", "file_write"])
    # 子 run：空 allowlist = 无工具（fail-closed），不得退化为「不收紧」
    assert orch._select_enabled_skill_specs(cfg, registry, [], strict=True) == []
    # 旧路径：空 = 不额外收紧（行为不变）
    assert len(orch._select_enabled_skill_specs(cfg, registry, [])) == 2


# ---------------------------------------------------------------------------
# 模式 min / 策略层强制
# ---------------------------------------------------------------------------


def test_danger_full_access_skips_native_high_risk_approval() -> None:
    assert orch._needs_user_approval(
        "shell_exec", policy_ask=False, danger_full_access=False
    ) is True
    assert orch._needs_user_approval(
        "shell_exec", policy_ask=False, danger_full_access=True
    ) is False
    assert orch._needs_user_approval(
        "shell_exec", policy_ask=True, danger_full_access=True
    ) is True, "受保护路径的 policy_ask 仍须确认"
    assert orch._needs_user_approval(
        "mcp__demo__tool", policy_ask=False, danger_full_access=True
    ) is True, "MCP 外部工具仍须确认"
    assert orch._needs_user_approval(
        "file_read", policy_ask=False, danger_full_access=False
    ) is False


def test_permission_mode_min_matrix() -> None:
    from app.safety.permission_policy import min_mode, normalize_child_mode

    assert normalize_child_mode("auto").value == "workspace_write"
    assert min_mode("read_only", "danger_full_access").value == "read_only"
    assert min_mode("danger_full_access", "read_only").value == "read_only"
    assert min_mode("danger_full_access", "auto").value == "workspace_write"
    assert min_mode("auto", "danger_full_access").value == "workspace_write"
    assert min_mode("workspace_write", "danger_full_access").value == "workspace_write"
    assert min_mode("danger_full_access", "danger_full_access").value == "danger_full_access"
    assert min_mode("danger_full_access", None).value == "danger_full_access"
    assert min_mode(None, None).value == "workspace_write"


def test_child_policy_forced_even_when_ag_permission_flag_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ag_permission_enabled", False)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    target = f"{WORKSPACE}/a.txt"
    # 旧路径：关闭时策略层不生效（零差异）
    assert orch._evaluate_permission_policy("file_write", {"path": target}, WORKSPACE) is None
    # 子 run：强制策略层，且 read_only 下写被拒（只收紧）
    decision = orch._evaluate_permission_policy(
        "file_write", {"path": target}, WORKSPACE,
        child_mode="read_only", require=True,
    )
    assert decision is not None and decision.effect.value == "deny"
    # 父更严时子不得放宽：父 read_only + 子请求 danger → read_only
    monkeypatch.setattr(settings, "ag_permission_mode", "read_only")
    decision = orch._evaluate_permission_policy(
        "file_write", {"path": target}, WORKSPACE,
        child_mode="danger_full_access", require=True,
    )
    assert decision is not None and decision.effect.value == "deny"


def test_team_member_state_permission_mode_enforced_without_delegate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WB-15 C1：团队通道（非 delegate）按 state.permission_mode 强制策略层。

    成员 execute 请求体带 permission_mode 后写入 state；即使 ``ag_permission_enabled``
    关闭，read_only 成员也不得执行写工具（与父全局取 min，只收紧）。
    """
    from langchain_core.messages import AIMessage

    executed: list[dict[str, Any]] = []

    async def handler(**kwargs: Any) -> ToolResult:
        executed.append(kwargs)
        return ToolResult(tool="file_write", ok=True, data={}, message="ok", elapsed_ms=1)

    spec = ToolSpec(
        code="file_write", name="写文件", description="写文件", category="file",
        phase="P1", parameters={"path": "p", "content": "c"}, handler=handler,
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry",
                        lambda: ToolRegistry((spec,)))
    model = _ScriptedModel([
        AIMessage(content="", tool_calls=[{
            "name": "file_write",
            "args": {"path": f"{WORKSPACE}/wb15-policy-tmp.txt", "content": "x"},
            "id": "c1", "type": "tool_call",
        }]),
        AIMessage(content="已改用只读方案"),
    ])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(settings, "ag_permission_enabled", False)
    monkeypatch.setattr(settings, "ag_permission_mode", "workspace_write")
    events: list[dict[str, Any]] = []

    async def capture_emit(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_semantic_event", capture_emit)

    state = _child_state(
        delegate_child=False,
        context_isolated=False,
        approval_task_id=None,
        permission_mode="read_only",
        tool_allowlist=[],
    )
    text = run(orch._call_llm_for_reply(
        state["agent_config"], [], workspace_path=WORKSPACE, agent_id=7, task_id=9001,
        state=state, trace=[], verifications=[],
    ))
    assert text == "已改用只读方案"
    assert executed == [], "read_only 团队成员不得执行写工具"
    assert any(
        event["type"] == "tool_call_blocked"
        and event["payload"]["reason_code"] == "policy_deny"
        for event in events
    )


def test_team_member_state_approval_routed_to_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WB-15 C1：非 delegate 团队成员按 state.approval_task_id 把审批归父任务。"""
    from langchain_core.messages import AIMessage

    executed: list[dict[str, Any]] = []

    async def handler(**kwargs: Any) -> ToolResult:
        executed.append(kwargs)
        return ToolResult(tool="kwey_write", ok=True, data={"path": "x"},
                          message="ok", elapsed_ms=1)

    spec = ToolSpec(
        code="kwey_write", name="Kwey 写入", description="写笔记", category="knowledge",
        phase="P1", parameters={"path": "p", "content": "c"}, handler=handler,
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry",
                        lambda: ToolRegistry((spec,)))
    model = _ScriptedModel([
        AIMessage(content="", tool_calls=[{
            "name": "kwey_write", "args": {"path": "x", "content": "y"}, "id": "c1",
            "type": "tool_call",
        }]),
        AIMessage(content="已写入"),
    ])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(settings, "tool_permission_enabled", True)
    panels: list[int] = []

    async def fake_panel(state: Any, *, request_id: str, **kwargs: Any) -> None:
        panels.append(int(state["task_id"]))
        assert orch.resolve_tool_permission(
            task_id=9001, request_id=request_id, decision="allow_once"
        ) is False, "成员任务 id 不得作为审批入口"
        assert orch.resolve_tool_permission(
            task_id=8001, request_id=request_id, decision="allow_once"
        ) is True

    monkeypatch.setattr(orch, "_emit_tool_permission_request", fake_panel)

    state = _child_state(
        delegate_child=False,
        context_isolated=False,
        approval_task_id=8001,
        permission_mode="workspace_write",
        tool_allowlist=[],
    )
    text = run(orch._call_llm_for_reply(
        state["agent_config"], [], workspace_path=WORKSPACE, agent_id=7, task_id=9001,
        state=state, trace=[], verifications=[],
    ))
    assert text == "已写入"
    assert panels == [8001], "许可面板必须归属父任务（团队审批集中）"
    assert len(executed) == 1


# ---------------------------------------------------------------------------
# 审批集中 leader / headless deny / 审计
# ---------------------------------------------------------------------------


def test_child_ask_routes_to_parent_and_parent_decision_applies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    panels: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    async def fake_panel(state: Any, *, request_id: str, **kwargs: Any) -> None:
        panels.append({"state": dict(state), "request_id": request_id, **kwargs})
        # 回执必须用父任务 id（leader）；子任务 id 无法自我批准
        assert orch.resolve_tool_permission(
            task_id=9001, request_id=request_id, decision="allow_once"
        ) is False, "子任务 id 不得作为审批入口"
        assert orch.resolve_tool_permission(
            task_id=8001, request_id=request_id, decision="allow_once"
        ) is True

    async def capture_emit(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_tool_permission_request", fake_panel)
    monkeypatch.setattr(orch, "_emit_semantic_event", capture_emit)

    decision = run(orch._request_tool_permission(
        state=_child_state(),
        task_id=9001,
        tool="kwey_write",
        args={"path": "a.md", "content": "secret-command-text"},
        workspace_path="ws",
        approval_task_id=8001,
    ))

    assert decision == "allow_once"
    # 面板归属父任务（leader 会话），不是子任务
    assert panels[0]["state"]["task_id"] == 8001
    # 审计：requested/decided 带 task/agent/run/request/decision/reason，且无命令原文
    requested = [e for e in events if e["type"] == "permission_requested"]
    decided = [e for e in events if e["type"] == "permission_decided"]
    assert len(requested) == 1 and len(decided) == 1
    assert requested[0]["task_id"] == 9001
    assert requested[0]["payload"]["agent_id"] == 7
    assert requested[0]["payload"]["approval_task_id"] == 8001
    assert decided[0]["payload"]["decision"] == "allow_once"
    assert decided[0]["payload"]["reason"] == "approved_once"
    forbidden = ("secret-command-text", '"args":', '"command":')
    for event in (requested[0], decided[0]):
        serialized = json.dumps(event, ensure_ascii=False)
        for token in forbidden:
            assert token not in serialized, f"审计事件不得存命令原文：{token}"


def test_headless_child_emits_no_approver_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    from langchain_core.messages import AIMessage

    executed: list[dict[str, Any]] = []

    async def handler(**kwargs):
        executed.append(kwargs)
        return ToolResult(tool="kwey_write", ok=True, data={}, message="ok", elapsed_ms=1)

    spec = ToolSpec(
        code="kwey_write", name="Kwey 写入", description="写笔记", category="knowledge",
        phase="P1", parameters={"path": "p", "content": "c"}, handler=handler,
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry((spec,)))
    model = _ScriptedModel([
        AIMessage(content="", tool_calls=[{
            "name": "kwey_write", "args": {"path": "x", "content": "y"}, "id": "c1",
            "type": "tool_call",
        }]),
        AIMessage(content="改用只读方案"),
    ])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(settings, "tool_permission_enabled", True)
    events: list[dict[str, Any]] = []

    async def capture_emit(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_semantic_event", capture_emit)

    state = _child_state(
        approval_task_id=None, interactive=False, tool_allowlist=["kwey_write"],
    )
    run(orch._call_llm_for_reply(
        state["agent_config"], [], workspace_path=WORKSPACE, agent_id=7, task_id=9001,
        state=state, trace=[], verifications=[],
    ))
    assert executed == [], "headless 子 run 不得执行需审批工具"
    decided = [e for e in events if e["type"] == "permission_decided"]
    assert decided and decided[0]["payload"]["decision"] == "deny"
    assert decided[0]["payload"]["reason"] == "no_approver"
    # R-03：审批事件载荷必须带 reason_code（Java reason_code 白名单）。
    assert decided[0]["payload"]["reason_code"] == "no_approver"
    assert decided[0]["payload"]["agent_id"] == 7
    assert "\"y\"" not in json.dumps(decided[0]["payload"], ensure_ascii=False)


def test_child_ask_with_approver_executes_after_leader_allow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.messages import AIMessage

    executed: list[dict[str, Any]] = []

    async def handler(**kwargs):
        executed.append(kwargs)
        return ToolResult(tool="kwey_write", ok=True, data={"path": "x"}, message="ok",
                          elapsed_ms=1)

    spec = ToolSpec(
        code="kwey_write", name="Kwey 写入", description="写笔记", category="knowledge",
        phase="P1", parameters={"path": "p", "content": "c"}, handler=handler,
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: ToolRegistry((spec,)))
    model = _ScriptedModel([
        AIMessage(content="", tool_calls=[{
            "name": "kwey_write", "args": {"path": "x", "content": "y"}, "id": "c1",
            "type": "tool_call",
        }]),
        AIMessage(content="已写入"),
    ])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(settings, "tool_permission_enabled", True)
    panels: list[int] = []

    async def fake_panel(state: Any, *, request_id: str, **kwargs: Any) -> None:
        panels.append(int(state["task_id"]))
        assert orch.resolve_tool_permission(
            task_id=8001, request_id=request_id, decision="allow_once"
        )

    monkeypatch.setattr(orch, "_emit_tool_permission_request", fake_panel)

    state = _child_state(tool_allowlist=["kwey_write"])
    text = run(orch._call_llm_for_reply(
        state["agent_config"], [], workspace_path=WORKSPACE, agent_id=7, task_id=9001,
        state=state, trace=[], verifications=[],
    ))
    assert text == "已写入"
    assert panels == [8001], "许可面板必须归属父任务（leader）"
    assert len(executed) == 1, "leader allow 后工具应执行"


def test_delegate_rejection_emits_permission_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient(delegate_response={
        "accepted": False,
        "status": "rejected",
        "reason_code": "permission_widening",
        "reason": "tool_allowlist 超出父授权",
    })
    _patch_java(monkeypatch, client)
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    events: list[dict[str, Any]] = []

    async def capture_emit(event_type: str, **kwargs: Any) -> None:
        events.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_semantic_event", capture_emit)

    token = delegate_context.set_delegate_context(
        delegate_context.DelegateCallContext(
            task_id=8001, user_id=3, agent_id=1, session_id="sess-1",
            workspace_path="ws", parent_task_id=None,
            state={"task_id": 8001, "context_isolated": False, "run_id": "parent-run"},
        )
    )
    try:
        result = run(delegate(agent_id=7, description="调研 X",
                              tool_allowlist=["shell_exec"]))
    finally:
        delegate_context.reset_delegate_context(token)

    assert result.ok is False
    assert result.data["reason_code"] == "permission_widening"
    decided = [e for e in events if e["type"] == "permission_decided"]
    assert decided and decided[0]["payload"]["decision"] == "deny"
    assert decided[0]["payload"]["reason"] == "permission_widening"
    assert decided[0]["payload"]["tool"] == "delegate"
    assert "shell_exec" not in json.dumps(decided[0], ensure_ascii=False)


def test_delegate_passes_permission_mode_and_mandate(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient(delegate_response={
        "accepted": True,
        "task_id": 9001,
        "agent_run_id": "run-9001",
        "status": "created",
        "parent_task_id": 8001,
        "agent_id": 7,
        "input_text": "子任务说明",
        "workspace_path": "ws",
        "effective_tools": ["file_read"],
        "permission_mode": "workspace_write",
        "mandate": _mandate(["file_read"]),
        "agent_config": {
            "id": 7,
            "name": "子Agent",
            "skills": [{"id": 1, "skill_code": "file_read", "name": "读文件"}],
        },
    })
    _patch_java(monkeypatch, client)
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    captured: dict[str, Any] = {}

    async def fake_runner(**kwargs):
        captured.update(kwargs)
        return {
            "agent_run_id": "run-9001", "task_id": 9001, "parent_task_id": 8001,
            "agent_id": 7, "status": "done", "summary": "ok",
        }

    monkeypatch.setattr(orch, "run_delegate_child", fake_runner)

    token = delegate_context.set_delegate_context(
        delegate_context.DelegateCallContext(
            task_id=8001, user_id=3, agent_id=1, session_id="sess-1",
            workspace_path="ws", parent_task_id=None,
            state={"task_id": 8001, "context_isolated": False, "run_id": "parent-run"},
        )
    )
    try:
        result = run(delegate(agent_id=7, description="调研 X", permission_mode="auto"))
    finally:
        delegate_context.reset_delegate_context(token)

    assert result.ok is True
    _parent_id, payload = client.delegate_calls[0]
    assert payload["permission_mode"] == "auto"
    assert captured["mandate"]["mandate_id"] == 77
    assert captured["permission_mode"] == "workspace_write"
    assert captured["interactive"] is True


def test_child_safety_point_checks_parent_mandate_revocation() -> None:
    """设计 §8.1：父 mandate 撤销 → 子 run 在安全点停止（不继续消耗父授权）。"""
    state = _child_state()
    # 子任务自身未撤销：通过
    orch._assert_child_mandates_active(state, 9001)
    # 父任务被撤销：安全点必须抛错
    orch._revoked_mandates[8001] = "parent revoked"
    try:
        with pytest.raises(orch.MandateRevokedError):
            orch._assert_child_mandates_active(state, 9001)
    finally:
        orch._revoked_mandates.pop(8001, None)
    # 清理后恢复
    orch._assert_child_mandates_active(state, 9001)


def test_semantic_events_module_accepts_attributed_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """payload 形状必须通过 semantic_events 的必填校验（用真实 build_event 复核）。"""
    event = semantic_events.build_event(
        event_type="permission_decided",
        task_id=9001,
        run_id="run-9001",
        semantic_key="permission:9001:abc:decided",
        payload={
            "request_id": "abc",
            "decision": "deny",
            "reason": "no_approver",
            "tool": "kwey_write",
            "agent_id": 7,
            "approval_task_id": 8001,
        },
    )
    assert event["event_type"] == "permission_decided"
    assert event["task_id"] == 9001
    assert event["payload"]["reason"] == "no_approver"