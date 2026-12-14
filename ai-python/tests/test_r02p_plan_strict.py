"""R-02P-Strict：计划编辑约束执行（计划外工具拒跑，V-2）。

背景（Gate B F 用例 FAIL）：plan edit 把计划改为只读 ``file_read`` 后，执行仍调用
``file_write`` 写盘（任务 done）——「计划只是提示词建议」。本文件覆盖修复后的契约：

1. edit 为 file_read 后，fake LLM 发 file_write → handler 未被调用、无文件、任务不
   error、ToolMessage 含「计划外」；
2. edit 为 file_read 后，file_read 可正常执行（门禁不误伤计划内工具）；
3. approve 未编辑（``plan_strict_tools=None``）时 file_write 仍执行（旧行为）；
4. ``plan_strict_tools=[]``（纯回答计划）时所有工具都跳过；
5. ``plan_instruction`` 注入执行 system prompt（【已确认的执行计划】段）；
6. ``await_confirmation`` 只在 edit / 带修改的 approve 时产出 strict 工具集合，
   approve 未修改保持 None，instruction 截断 500。

不调真实 LLM/Redis/Java/WS：全部使用 ``test_orchestrator`` 的进程内替身。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

import pytest

from app.core import orchestrator as orch
from app.schemas.internal import AgentConfig, ToolRef
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry, ToolSpec


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 替身 / 夹具
# ---------------------------------------------------------------------------


class _WriteHandler:
    """假的 file_write：被调用即真的写文件（用于证明「没写盘」是门禁而非巧合）。"""

    def __init__(self, target: Path) -> None:
        self.target = target
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls.append(kwargs)
        self.target.write_text(str(kwargs.get("content") or "x"), encoding="utf-8")
        return ToolResult(
            tool="file_write",
            ok=True,
            data={"path": str(self.target), "size": self.target.stat().st_size},
            message=f"已写入 {self.target.name}",
            elapsed_ms=2,
        )


def _file_read_spec(handler: Any) -> ToolSpec:
    return ToolSpec(
        code="file_read",
        name="读文件",
        description="读取工作区内的文件内容。",
        category="file",
        phase="P1",
        parameters={"path": "文件路径"},
        handler=handler,
    )


def _file_write_spec(handler: Any) -> ToolSpec:
    return ToolSpec(
        code="file_write",
        name="写文件",
        description="在工作区内写出文件。",
        category="file",
        phase="P1",
        parameters={"path": "目标路径", "content": "内容", "mode": "写入模式"},
        handler=handler,
    )


def _agent_config() -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=5,
        temperature=0.2,
        tools=[
            ToolRef(id=1, tool_code="file_read", name="读文件"),
            ToolRef(id=2, tool_code="file_write", name="写文件"),
        ],
    )


def _patch_execute_io(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """替换执行期的 WS/Java 回调（保留工具循环本体）。"""
    captured: dict[str, list[Any]] = {"progress": [], "steps": [], "reports": []}

    async def _fake_progress(*args: Any, **kwargs: Any) -> None:
        captured["progress"].append(kwargs)

    async def _fake_message(*args: Any, **kwargs: Any) -> None:
        return None

    async def _fake_semantic(*args: Any, **kwargs: Any) -> None:
        return None

    async def _fake_report_plan(
        task_id: Optional[int], run_id: Optional[str], plan_progress: Any
    ) -> None:
        captured["reports"].append([dict(step) for step in plan_progress])

    monkeypatch.setattr(orch, "_emit_task_progress", _fake_progress)
    monkeypatch.setattr(orch, "_emit_conversation_message", _fake_message)
    monkeypatch.setattr(orch, "_emit_semantic_event", _fake_semantic)
    monkeypatch.setattr(orch, "_report_plan_progress", _fake_report_plan)
    return captured


def _exec_state(
    workspace: Path,
    *,
    strict: Optional[list[str]],
    instruction: str = "",
    plan_steps: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    steps = plan_steps if plan_steps is not None else [
        {"order": 1, "description": "读取源文件", "tool": "file_read"}
    ]
    return {
        "task_id": 9101,
        "agent_id": 1,
        "user_id": 7,
        "command_mode": "plan",
        "agent_config": _agent_config(),
        "input_text": "改为只读执行",
        "workspace_path": str(workspace),
        "conversation_history": [],
        "run_id": "run-strict-9101",
        "session_id": "sess-strict-9101",
        "plan_steps": steps,
        "plan_hash": orch.compute_plan_hash(steps),
        "plan_version": 2,
        "plan_strict_tools": strict,
        "plan_instruction": instruction,
    }


def _tool_messages(model: Any) -> list[str]:
    return [
        str(message.content)
        for message in (model.seen_messages[-1] if model.seen_messages else [])
        if getattr(message, "type", "") == "tool"
    ]


def _patch_registry(
    monkeypatch: pytest.MonkeyPatch, read_handler: Any, write_handler: Any
) -> None:
    registry = ToolRegistry(
        (_file_read_spec(read_handler), _file_write_spec(write_handler))
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)


# ---------------------------------------------------------------------------
# 1. edit=file_read 后，file_write 被计划门禁跳过（不写盘 / 任务不 error）
# ---------------------------------------------------------------------------


def test_edit_to_read_only_skips_file_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )

    target = tmp_path / "should-not-exist.txt"
    read_spy = _SpyHandler(
        result=ToolResult(
            tool="file_read", ok=True, data={"content": "SRC"}, message="读取成功", elapsed_ms=1
        )
    )
    write = _WriteHandler(target)
    _patch_registry(monkeypatch, read_spy, write)

    model = _FakeChatModel(
        [
            _ai_tool_call("file_write", {"path": str(target), "content": "WRITTEN"}),
            _ai_text("计划已改为只读，未创建任何文件。"),
        ]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    captured = _patch_execute_io(monkeypatch)

    state = _exec_state(
        tmp_path, strict=["file_read"], instruction="改为只读执行：只读取源文件"
    )
    # 本用例验证 R-02P-Strict 计划门禁本身；Plan 模式只读门禁由独立用例覆盖。
    state["command_mode"] = "execute"
    out = run(orch.execute_node(state))

    assert write.calls == [], "计划外 file_write 不得执行 handler"
    assert not target.exists(), "计划已改为只读：不得写盘"
    assert out["final_output"].startswith("计划已改为只读，未创建任何文件。")
    # 计划内 file_read 未执行 → 如实 skipped 并在回复里说明（不伪造 done）。
    assert "未执行（计划中跳过 1 步" in out["final_output"]
    assert out["verification_blockers"] == [], "计划门禁跳过不是 failed 验证（不得阻断 done）"
    assert not out["final_output"].startswith("⚠️")

    tool_messages = _tool_messages(model)
    assert tool_messages, "跳过计划外工具必须回灌 ToolMessage"
    assert any("计划外" in content and "file_write" in content for content in tool_messages)
    assert any("不要重试" in content for content in tool_messages)

    # 进度事件 + task_step 均记 skipped（工具未执行，不进 plan_progress done/extra）。
    assert any(call.get("tool_used") == "file_write" for call in captured["progress"])
    assert [step["status"] for step in out["plan_progress"]] == ["skipped"]


# ---------------------------------------------------------------------------
# 2. edit=file_read 后，计划内 file_read 正常执行
# ---------------------------------------------------------------------------


def test_edit_to_read_only_allows_file_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )

    read_spy = _SpyHandler(
        result=ToolResult(
            tool="file_read", ok=True, data={"content": "SRC"}, message="读取成功", elapsed_ms=1
        )
    )
    write = _WriteHandler(tmp_path / "unused.txt")
    _patch_registry(monkeypatch, read_spy, write)

    model = _FakeChatModel(
        [
            _ai_tool_call("file_read", {"path": str(tmp_path / "source.txt")}),
            _ai_text("源文件内容为 SRC"),
        ]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    _patch_execute_io(monkeypatch)

    out = run(orch.execute_node(_exec_state(tmp_path, strict=["file_read"])))

    assert len(read_spy.calls) == 1, "计划内工具必须正常执行"
    assert write.calls == []
    assert out["final_output"] == "源文件内容为 SRC"
    assert [step["status"] for step in out["plan_progress"]] == ["done"]


# ---------------------------------------------------------------------------
# 3. approve 未编辑（strict=None）时 file_write 仍执行（旧行为）
# ---------------------------------------------------------------------------


def test_plain_approve_still_executes_file_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )

    target = tmp_path / "approved.txt"
    read_spy = _SpyHandler(
        result=ToolResult(tool="file_read", ok=True, data={}, message="ok", elapsed_ms=1)
    )
    write = _WriteHandler(target)
    _patch_registry(monkeypatch, read_spy, write)

    model = _FakeChatModel(
        [
            _ai_tool_call("file_write", {"path": str(target), "content": "OK"}),
            _ai_text("文件已创建"),
        ]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    _patch_execute_io(monkeypatch)

    state = _exec_state(
        tmp_path,
        strict=None,
        plan_steps=[{"order": 1, "description": "写入 approved.txt", "tool": "file_write"}],
    )
    # strict=None 不得收紧工具；Plan 模式只读门禁由独立用例覆盖。
    state["command_mode"] = "execute"
    out = run(orch.execute_node(state))

    assert len(write.calls) == 1, "approve 未编辑时 file_write 必须照旧执行"
    assert target.exists()
    assert [step["status"] for step in out["plan_progress"]] == ["done"]


# ---------------------------------------------------------------------------
# 4. plan_strict_tools=[]：只允许纯回答，所有工具跳过
# ---------------------------------------------------------------------------


def test_empty_strict_tools_skips_every_tool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _ai_text,
        _ai_tool_call,
        _patch_ws,
    )

    read_spy = _SpyHandler(
        result=ToolResult(tool="file_read", ok=True, data={}, message="ok", elapsed_ms=1)
    )
    write = _WriteHandler(tmp_path / "never.txt")
    _patch_registry(monkeypatch, read_spy, write)

    model = _FakeChatModel(
        [
            _ai_tool_call("file_read", {"path": str(tmp_path / "a.txt")}),
            _ai_text("按你的要求只做说明，不调用工具。"),
        ]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    _patch_execute_io(monkeypatch)

    state = _exec_state(
        tmp_path,
        strict=[],
        plan_steps=[{"order": 1, "description": "只做文字说明", "tool": "none"}],
    )
    out = run(orch.execute_node(state))

    assert read_spy.calls == [] and write.calls == [], "strict=[] 时所有工具都跳过"
    assert out["final_output"].startswith("按你的要求只做说明，不调用工具。")
    assert "未执行（计划中跳过 1 步" in out["final_output"]
    assert out["verification_blockers"] == []
    tool_messages = _tool_messages(model)
    assert any("已跳过" in content for content in tool_messages)


# ---------------------------------------------------------------------------
# 5. plan_instruction 注入执行 system prompt
# ---------------------------------------------------------------------------


def test_plan_instruction_injected_into_system_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from test_orchestrator import (
        _FakeChatModel,
        _FakeJavaClient,
        _SpyHandler,
        _ai_text,
        _patch_ws,
    )

    read_spy = _SpyHandler(
        result=ToolResult(tool="file_read", ok=True, data={}, message="ok", elapsed_ms=1)
    )
    write = _WriteHandler(tmp_path / "never.txt")
    _patch_registry(monkeypatch, read_spy, write)

    model = _FakeChatModel([_ai_text("好的")])
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    _patch_ws(monkeypatch)
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )

    state = _exec_state(
        tmp_path,
        strict=["file_read"],
        instruction="改为只读执行：只读取源文件，不创建、不修改任何文件",
    )
    run(
        orch._call_llm_for_reply(
            state["agent_config"],
            [{"role": "user", "content": "改为只读执行"}],
            workspace_path=str(tmp_path),
            agent_id=1,
            task_id=9101,
            state=state,
            plan_steps=state["plan_steps"],
        )
    )

    first_call = model.seen_messages[0]
    system_text = str(first_call[0].content)
    assert "【已确认的执行计划】" in system_text
    assert "用户编辑意见：" in system_text
    assert "只读取源文件，不创建、不修改任何文件" in system_text
    assert "必须严格遵守" in system_text
    assert "与计划冲突的工具调用一律不做" in system_text
    assert "只允许使用以下工具：file_read" in system_text


# ---------------------------------------------------------------------------
# 6. await_confirmation：仅 edit / 带修改的 approve 产出 strict 工具集合
# ---------------------------------------------------------------------------


def _patch_interrupt(monkeypatch: pytest.MonkeyPatch, decision: Any) -> None:
    monkeypatch.setattr("langgraph.types.interrupt", lambda payload: decision)


def _patch_emit_updated(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _noop(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_plan_updated", _noop)


def _confirm_state(**overrides: Any) -> dict[str, Any]:
    steps = [{"order": 1, "description": "写入报告", "tool": "file_write"}]
    state: dict[str, Any] = {
        "task_id": 9201,
        "agent_id": 1,
        "user_id": 7,
        "plan_steps": steps,
        "plan_hash": orch.compute_plan_hash(steps),
        "plan_version": 1,
        "plan_revision": 0,
    }
    state.update(overrides)
    return state


def test_await_confirmation_edit_sets_strict_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_emit_updated(monkeypatch)
    _patch_interrupt(
        monkeypatch,
        {
            "decision": "edit",
            "instruction": "改为只读",
            "plan_steps": [{"description": "读取源文件", "tool": "file_read"}],
        },
    )
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert out["plan_strict_tools"] == ["file_read"]
    assert out["plan_instruction"] == "改为只读"
    assert out["plan_decision"] == "edit"
    assert orch._route_after_confirmation(out) == "execute"


def test_await_confirmation_plain_approve_keeps_strict_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_interrupt(monkeypatch, {"decision": "approve"})
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert out["plan_strict_tools"] is None, "approve 未修改：计划仍是指导，不收紧"


def test_await_confirmation_edit_instruction_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_emit_updated(monkeypatch)
    _patch_interrupt(
        monkeypatch,
        {
            "decision": "edit",
            "instruction": "只读" * 300,
            "plan_steps": [{"description": "读取源文件", "tool": "file_read"}],
        },
    )
    out = run(orch.await_confirmation_node(_confirm_state()))
    assert len(out["plan_instruction"]) == orch.PLAN_INSTRUCTION_MAX_CHARS == 500
    assert out["plan_strict_tools"] == ["file_read"]