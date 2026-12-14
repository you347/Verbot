"""本文件用途
------------
WB-8 单测：``delegate`` 工具 + Java internal 调用 + 上下文隔离（D3）+ 结果协议（D4）+
限额/取消，以及 flag=false 的零差异。

依据
----
- ``doc/电子规划/ag/cards/WB-8-DELEGATE.md`` §1/§4/§5；
- ``doc/电子规划/ag/design/AgentRun-与子智能体.md`` §3/§4/§9；
- WB-6 2026-11-23 已签口径 D2/D3/D4/D7/D8。

纪律
----
- 不触网、不写真实 DB：Java 回调客户端用进程内替身，LLM 用脚本化模型；
- 「flag=false 零差异」以工具目录快照断言；旧 supervisor 路径（context_isolated 缺省）
  的副作用以回调计数断言（V-3/V-5）。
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
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.schemas.delegate import SUMMARY_MAX_BYTES  # noqa: E402
from app.schemas.internal import AgentConfig, ToolRef  # noqa: E402
from app.tools import delegate_context  # noqa: E402
from app.tools.base import ToolResult  # noqa: E402
from app.tools.delegate_tool import DELEGATE_TOOL_CODE, delegate  # noqa: E402
from app.tools.registry import ToolRegistry  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeJavaClient:
    """记录 delegate/回调调用；返回可脚本化的 delegate 响应。"""

    def __init__(self, delegate_response: Optional[dict[str, Any]] = None) -> None:
        self.delegate_response = delegate_response or {
            "accepted": True,
            "task_id": 9001,
            "agent_run_id": "run-9001",
            "status": "created",
            "parent_task_id": 8001,
            "agent_id": 7,
            "input_text": "子任务说明",
            "workspace_path": "ws",
            "effective_tools": ["file_read"],
            "agent_config": {
                "id": 7,
                "name": "子Agent",
                "tools": [{"id": 1, "tool_code": "file_read", "name": "读文件"}],
            },
        }
        self.delegate_calls: list[tuple[int, dict[str, Any]]] = []
        self.status_calls: list[tuple[int, dict[str, Any]]] = []
        self.conv_calls: list[Any] = []
        self.notify_calls: list[Any] = []
        self.report_calls: list[Any] = []
        self.delegate_error: Optional[BaseException] = None

    async def delegate_subtask(self, parent_task_id: int, payload: dict[str, Any]):
        self.delegate_calls.append((parent_task_id, payload))
        if self.delegate_error is not None:
            raise self.delegate_error
        return self.delegate_response

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.status_calls.append((task_id, kwargs))
        return {}

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        self.conv_calls.append(payload)
        return {}

    async def report_notification(self, payload: Any) -> dict[str, Any]:
        self.notify_calls.append(payload)
        return {}

    async def report_work_report(self, payload: Any) -> dict[str, Any]:
        self.report_calls.append(payload)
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
        tools=[ToolRef(id=i + 1, tool_code=code, name=code) for i, code in enumerate(tools or [])],
    )


def _delegate_context(state: Optional[dict[str, Any]] = None, *, parent_task_id=None):
    merged = {
        "task_id": 8001,
        "user_id": 3,
        "session_id": "sess-1",
        "workspace_path": "ws",
        "parent_task_id": parent_task_id,
        "context_isolated": False,
        "run_id": "parent-run",
        "user_input": "",
    }
    if state:
        merged.update(state)
    return delegate_context.DelegateCallContext(
        task_id=int(merged["task_id"]),
        user_id=int(merged["user_id"]),
        agent_id=1,
        session_id=str(merged.get("session_id") or ""),
        workspace_path=str(merged.get("workspace_path") or ""),
        parent_task_id=merged.get("parent_task_id"),
        state=merged,
    )


def _d4(*, status: str = "done", summary: str = "子任务完成") -> dict[str, Any]:
    return {
        "agent_run_id": "run-9001",
        "task_id": 9001,
        "parent_task_id": 8001,
        "agent_id": 7,
        "status": status,
        "summary": summary,
        "artifacts": [],
        "diff": {"available": False},
        "checkpoint_refs": [{"unavailable": True}],
        "conflicts": [],
        "usage": {"tokens_used": 12, "duration_ms": 5, "is_estimated": True},
        "error": None if status == "done" else {"code": status},
        "open_issues": [],
        "evidence": [{"kind": "task", "task_id": 9001}],
    }


def _mandate(tools: Optional[list[str]] = None, workspace_path: str = "ws") -> dict[str, Any]:
    """WB-10：Java 侧签发的子 Mandate 引用（Python 执行前复核用）。"""
    return {
        "mandate_id": 77,
        "policy_version": "pv-wb10",
        "allowed_tools": list(tools or ["file_read"]),
        "workspace_path": workspace_path,
    }


# ---------------------------------------------------------------------------
# V-5：flag=false 工具目录零差异；flag=true 才出现 delegate
# ---------------------------------------------------------------------------


def test_registry_flag_false_no_delegate() -> None:
    settings.ag_subagent_delegate_enabled = False
    codes = {spec.code for spec in ToolRegistry().list_all()}
    assert DELEGATE_TOOL_CODE not in codes
    # 既有工具目录不因本卡增减
    assert {"file_read", "file_write", "web_search", "kwey_read"} <= codes


def test_registry_flag_true_registers_delegate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    registry = ToolRegistry()
    spec = registry.get(DELEGATE_TOOL_CODE)
    assert spec is not None
    assert spec.enabled
    assert set(spec.parameters) >= {"agent_id", "description", "tool_allowlist"}
    # 2026-12-13：预算功能已移除，工具目录不再暴露 budget 参数
    assert "budget" not in spec.parameters
    # schema 必填/类型（LLM 原生 tool calling）
    schemas = orch._build_tool_schemas([spec])
    fn = schemas[0]["function"]
    assert fn["name"] == DELEGATE_TOOL_CODE
    assert fn["parameters"]["required"] == ["agent_id", "description"]
    assert fn["parameters"]["properties"]["agent_id"]["type"] == "integer"
    assert fn["parameters"]["properties"]["tool_allowlist"]["type"] == "array"
    assert fn["parameters"]["properties"]["depends_on"]["items"]["type"] == "integer"


# ---------------------------------------------------------------------------
# delegate 工具：成功 / 拒绝 / 异常
# ---------------------------------------------------------------------------


def _run_tool(monkeypatch: pytest.MonkeyPatch, client: _FakeJavaClient, *, ctx=None,
              runner=None, **kwargs):
    _patch_java(monkeypatch, client)
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    if runner is not None:
        monkeypatch.setattr(orch, "run_delegate_child", runner)

    token = delegate_context.set_delegate_context(ctx or _delegate_context())
    try:
        return run(delegate(**kwargs))
    finally:
        delegate_context.reset_delegate_context(token)


def test_delegate_success_returns_d4(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    captured: dict[str, Any] = {}

    async def fake_runner(**kwargs):
        captured.update(kwargs)
        return _d4(summary="子任务完成：找到了 3 个文件")

    result = _run_tool(
        monkeypatch, client, runner=fake_runner,
        agent_id=7, description="调研 X", tool_allowlist=["file_read"], budget=1000,
        constraints=["只读"], references=["message:901"],
    )

    assert isinstance(result, ToolResult)
    assert result.ok is True
    assert result.data["agent_run_id"] == "run-9001"
    assert result.data["summary"].startswith("子任务完成")
    # Java 请求载荷：只传任务+约束+引用，不传父历史/CoT
    parent_task_id, payload = client.delegate_calls[0]
    assert parent_task_id == 8001
    assert payload["agent_id"] == 7
    assert payload["description"] == "调研 X"
    assert payload["tool_allowlist"] == ["file_read"]
    # 2026-12-13：budget 入参被忽略，不再下发到 Java
    assert "budget" not in payload
    assert payload["constraints"] == ["只读"]
    assert payload["references"] == ["message:901"]
    assert "conversation_history" not in json.dumps(payload, ensure_ascii=False)
    # 执行接线：隔离 + 生效工具 + 子 run id 来自 Java
    assert captured["agent_run_id"] == "run-9001"
    assert captured["task_id"] == 9001
    assert captured["parent_task_id"] == 8001
    assert captured["tool_allowlist"] == ["file_read"]
    assert captured["context_isolated"] is True


def test_delegate_rejection_not_masked(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient(delegate_response={
        "accepted": False,
        "status": "rejected",
        "reason_code": "children_limit",
        "reason": "单父任务子任务数已达上限",
    })
    called: list[Any] = []

    async def fake_runner(**kwargs):
        called.append(kwargs)
        return _d4()

    result = _run_tool(monkeypatch, client, runner=fake_runner, agent_id=7, description="x")

    assert result.ok is False
    assert result.data["reason_code"] == "children_limit"
    assert "children_limit" in result.message
    assert called == [], "拒绝时不得执行子 run"


def test_delegate_transport_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    client.delegate_error = ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=502)

    with pytest.raises(ApiError):
        _run_tool(monkeypatch, client, agent_id=7, description="x")


def test_delegate_depth_guard_without_java_call(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    ctx = _delegate_context(parent_task_id=8000)  # 当前 run 已是子任务
    result = _run_tool(monkeypatch, client, ctx=ctx, agent_id=7, description="x")
    assert result.ok is False
    assert result.data["reason_code"] == "depth_limit"
    assert client.delegate_calls == []


def test_delegate_disabled_flag_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", False)
    token = delegate_context.set_delegate_context(_delegate_context())
    try:
        result = run(delegate(agent_id=7, description="x"))
    finally:
        delegate_context.reset_delegate_context(token)
    assert result.ok is False
    assert result.data["reason_code"] == "delegate_disabled"
    assert client.delegate_calls == []


# ---------------------------------------------------------------------------
# V-3：D3 上下文隔离（persist/notify 副作用计数；旧路径不变）
# ---------------------------------------------------------------------------


def _worker_state(*, isolated: bool, agent_id: int = 7) -> dict[str, Any]:
    return {
        "task_id": 9001,
        "agent_id": agent_id,
        "user_id": 3,
        "session_id": "sess-1",
        "run_id": "run-9001",
        "parent_task_id": 8001,
        "command_mode": "goal",
        "agent_config": _agent_config(agent_id=agent_id),
        "input_text": "子任务说明",
        "workspace_path": "ws",
        "conversation_history": [
            {"role": "user", "content": "子任务说明"},
            {"role": "assistant", "content": "子任务完成"},
        ],
        "final_output": "子任务完成",
        "tokens_used": 12,
        "budget_exceeded": False,
        "verification_blockers": [],
        "tool_trace": [],
        "context_isolated": isolated,
    }


def _patch_memory(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"remember_turn": 0, "extract": 0, "result_summary": 0}

    async def remember_turn(**kwargs):
        calls["remember_turn"] += 1

    async def extract(**kwargs):
        calls["extract"] += 1
        return []

    async def result_summary(**kwargs):
        calls["result_summary"] += 1

    async def noop_set_agent_status(**kwargs):
        return None

    monkeypatch.setattr(orch, "_remember_turn", remember_turn)
    monkeypatch.setattr(orch, "_extract_long_term_memories", extract)
    monkeypatch.setattr(orch, "_remember_result_summary", result_summary)
    # 不触真实 Redis（notify_node 会写 agent 实时状态）
    monkeypatch.setattr("app.core.state.set_agent_status", noop_set_agent_status)
    return calls


def test_isolated_child_writes_no_parent_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)
    ws = _patch_ws(monkeypatch)
    calls = _patch_memory(monkeypatch)

    run(orch.persist_node(_worker_state(isolated=True)))
    run(orch.notify_node(_worker_state(isolated=True)))

    assert client.conv_calls == [], "隔离子 run 不得写父 conversation"
    assert client.notify_calls == [], "隔离子 run 不得发父 notification"
    assert calls == {"remember_turn": 0, "extract": 0, "result_summary": 0}
    # conversation_message（WS）也不得进父会话
    assert all(e.get("type") != "conversation_message" for e in ws.events)
    assert all(e.get("type") != "notification" for e in ws.events)
    assert all(e.get("type") != "tts_request" for e in ws.events)
    # 子任务状态与工作简报仍要落（D4；不是「什么都不写」）
    assert any(call[0] == 9001 for call in client.status_calls)
    assert client.report_calls, "隔离子 run 仍应写自己的 work_report"
    report = client.report_calls[0]
    evidence = report.evidence or []
    d4_entries = [e for e in evidence if e.get("kind") == "agent_run_result_v1"]
    assert d4_entries, "work_reports.evidence 应含 D4 约定键"
    assert d4_entries[0]["agent_run_id"] == "run-9001"
    assert d4_entries[0]["parent_task_id"] == 8001
    assert d4_entries[0]["checkpoint_status"] == "unavailable"


def test_non_isolated_worker_keeps_old_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    """旧 supervisor worker（context_isolated 缺省/False）行为不变。"""
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)
    ws = _patch_ws(monkeypatch)
    calls = _patch_memory(monkeypatch)

    run(orch.persist_node(_worker_state(isolated=False)))
    run(orch.notify_node(_worker_state(isolated=False)))

    assert len(client.conv_calls) == 1, "旧路径仍写 conversation"
    # notifications 只承载真正的 notification（task_done）；tts_request 只走 WS，
    # 不再落库（否则空 title/content 会被 Java @NotBlank 拒绝，制造假失败告警）。
    assert len(client.notify_calls) == 1, "只有 task_done 落 notifications"
    assert client.notify_calls[0].get("type") == "task_done"
    assert calls["remember_turn"] == 1
    assert calls["result_summary"] == 1
    # notify_node 走 WS：notification + tts_request（persist_node 不发会话消息）
    assert any(e.get("type") == "notification" for e in ws.events)
    assert any(e.get("type") == "tts_request" for e in ws.events)


# ---------------------------------------------------------------------------
# D4：摘要 ≤2KB + 引用；timeout / cancel
# ---------------------------------------------------------------------------


def test_run_delegate_child_summary_bytes_and_refs(monkeypatch: pytest.MonkeyPatch) -> None:
    long_text = "汉" * 3000  # 3 字 1 字节 → 9000 字节，必须截到 ≤2048 字节

    async def fake_supervisor(**kwargs):
        return {
            "subtasks": [{"task_id": 9001, "status": "done", "result": long_text}],
            "reports": [{
                "task_id": 9001,
                "status": "done",
                "summary": long_text[:500],
                "tool_trace": [
                    {"tool": "file_write", "ok": True, "elapsed_ms": 3, "data": {"path": "out/a.md", "size": 10}},
                    {"tool": "file_read", "ok": True, "elapsed_ms": 1, "data": {}},
                ],
                "tokens_used": 42,
            }],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)

    result = run(orch.run_delegate_child(
        agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
        prompt="子任务说明",
        agent_config_payload={"id": 7, "name": "子Agent", "tools": []},
        workspace_path="ws", user_id=3, tool_allowlist=["file_read"],
        mandate=_mandate(["file_read"]),
    ))
    assert len(result["summary"].encode("utf-8")) <= SUMMARY_MAX_BYTES
    assert result["summary"], "摘要不得为空"
    assert result["artifacts"] == [{"type": "file", "path": "out/a.md", "size_bytes": 10, "source_tool": "file_write"}]
    kinds = {item["kind"] for item in result["evidence"]}
    assert {"task", "agent_run", "tool_call"} <= kinds
    assert result["usage"]["tokens_used"] == 42
    assert result["checkpoint_refs"][0]["unavailable"] is True
    assert result["status"] == "done"


def test_run_delegate_child_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_supervisor(**kwargs):
        return {
            "subtasks": [{"task_id": 9001, "status": "timeout", "error": "子任务执行超时"}],
            "reports": [{"task_id": 9001, "status": "timeout", "summary": "超时", "open_issues": ["子任务执行超时"]}],
        }

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)
    result = run(orch.run_delegate_child(
        agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
        prompt="x",
        agent_config_payload={"id": 7, "name": "子Agent", "tools": []},
        workspace_path="ws", user_id=3,
        tool_allowlist=["file_read"], mandate=_mandate(["file_read"]),
    ))
    assert result["status"] == "timeout"
    assert result["error"]["code"] == "timeout"
    assert "timeout" in result["open_issues"][0]


def test_run_delegate_child_cancel_reports_and_reraises(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)

    async def fake_supervisor(**kwargs):
        raise asyncio.CancelledError()

    monkeypatch.setattr(orch, "run_supervisor_task", fake_supervisor)

    with pytest.raises(asyncio.CancelledError):
        run(orch.run_delegate_child(
            agent_run_id="run-9001", task_id=9001, parent_task_id=8001, agent_id=7,
            prompt="x",
            agent_config_payload={"id": 7, "name": "子Agent", "tools": []},
            workspace_path="ws", user_id=3,
            tool_allowlist=["file_read"], mandate=_mandate(["file_read"]),
        ))
    assert client.status_calls, "取消后必须回调子任务终态（级联）"
    assert client.status_calls[0][0] == 9001
    assert client.status_calls[0][1]["status"] == "cancelled"
    assert client.status_calls[0][1]["run_id"] == "run-9001"


# ---------------------------------------------------------------------------
# D7：工具白名单只收紧 + headless ask→deny
# ---------------------------------------------------------------------------


def test_select_enabled_specs_applies_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.tools.registry import ToolSpec

    def _spec(code: str) -> ToolSpec:
        return ToolSpec(
            code=code, name=code, description=code, category="file", phase="P1",
            parameters={"path": "p"},
        )

    registry = ToolRegistry((_spec("file_read"), _spec("file_write")))
    cfg = _agent_config(tools=["file_read", "file_write"])
    selected = orch._select_enabled_skill_specs(cfg, registry, ["file_read"])
    assert [spec.code for spec in selected] == ["file_read"]
    # None/空 = 不额外收紧（旧路径）
    assert len(orch._select_enabled_skill_specs(cfg, registry, None)) == 2
    assert len(orch._select_enabled_skill_specs(cfg, registry, [])) == 2


class _ScriptedModel:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.calls = 0
        self.bound_schemas: Optional[list[dict[str, Any]]] = None

    def bind_tools(self, schemas: list[dict[str, Any]]):
        self.bound_schemas = schemas
        return self

    async def ainvoke(self, messages: list[Any]):
        index = min(self.calls, len(self.replies) - 1)
        self.calls += 1
        return self.replies[index]


def test_headless_child_denies_high_risk_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    from langchain_core.messages import AIMessage

    from app.tools.registry import ToolSpec

    executed: list[dict[str, Any]] = []

    async def handler(**kwargs):
        executed.append(kwargs)
        return ToolResult(tool="kwey_write", ok=True, data={"path": "x"}, message="ok", elapsed_ms=1)

    # kwey_write 属 _HIGH_RISK_TOOLS（需要用户点头）；headless 子 run 必须转 deny。
    spec = ToolSpec(
        code="kwey_write", name="Kwey 写入", description="写笔记", category="knowledge", phase="P1",
        parameters={"path": "p", "content": "c"}, handler=handler,
    )
    registry = ToolRegistry((spec,))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)

    model = _ScriptedModel([
        AIMessage(content="", tool_calls=[{
            "name": "kwey_write", "args": {"path": "x", "content": "y"}, "id": "c1", "type": "tool_call",
        }]),
        AIMessage(content="改用只读方案"),
    ])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    client = _FakeJavaClient()
    _patch_java(monkeypatch, client)
    blocked: list[dict[str, Any]] = []

    async def capture_blocked(event_type, **kwargs):
        blocked.append({"type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_tool_call_event", capture_blocked)
    monkeypatch.setattr(settings, "tool_permission_enabled", True)

    state = {
        "task_id": 9001,
        "agent_id": 7,
        "user_id": 3,
        "session_id": "",
        "command_mode": "goal",
        "agent_config": _agent_config(tools=["kwey_write"]),
        "input_text": "写笔记",
        "workspace_path": str(AI_PYTHON_DIR),
        "conversation_history": [],
        "final_output": "",
        "context_isolated": True,
        "tool_allowlist": ["kwey_write"],
        "run_id": "run-9001",
    }
    text = run(orch._call_llm_for_reply(
        state["agent_config"], [], workspace_path=str(AI_PYTHON_DIR), agent_id=7, task_id=9001,
        state=state, trace=[], verifications=[],
    ))
    assert text == "改用只读方案"
    assert executed == [], "headless 子 run 不得弹出审批/执行高风险工具"
    assert any(item.get("reason_code") == "no_approver" for item in blocked)

def test_parent_delegate_tool_binding_only_when_flag_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """WB-8：delegate 不在 Agent 技能表；只有 flag 开启且父任务才追加，子 run strict 不加。"""
    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", True)
    # 本地 registry 已含 delegate；绕过 guard_tool_call 对进程单例的二次门禁检查。
    monkeypatch.setattr("app.tools.registry.guard_tool_call", lambda code: None)
    registry = ToolRegistry()
    parent = _agent_config(tools=[])
    parent_specs = orch._select_enabled_skill_specs(
        parent, registry, include_delegate=True
    )
    assert "delegate" in {spec.code for spec in parent_specs}
    child_specs = orch._select_enabled_skill_specs(
        parent, registry, tool_allowlist=["file_read"], strict=True, include_delegate=True
    )
    assert "delegate" not in {spec.code for spec in child_specs}

    monkeypatch.setattr(settings, "ag_subagent_delegate_enabled", False)
    disabled_registry = ToolRegistry()
    disabled_specs = orch._select_enabled_skill_specs(
        parent, disabled_registry, include_delegate=True
    )
    assert "delegate" not in {spec.code for spec in disabled_specs}
