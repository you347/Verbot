"""P1 ReAct 同轮工具批处理门禁（纯函数，不执行工具）。"""

from app.core.orchestrator import READONLY_BATCH_TOOLS, _split_tool_batch


def _call(name: str, call_id: str) -> dict:
    return {"name": name, "id": call_id, "args": {}}


def test_readonly_batch_is_kept_together() -> None:
    calls = [_call("file_read", "a"), _call("grep", "b"), _call("web_search", "c")]
    allowed, skipped = _split_tool_batch(calls)
    assert allowed == calls
    assert skipped == []


def test_mixed_batch_keeps_only_first_and_reports_rest() -> None:
    calls = [_call("file_read", "a"), _call("file_edit", "b"), _call("shell_exec", "c")]
    allowed, skipped = _split_tool_batch(calls)
    assert allowed == [calls[0]]
    assert skipped == calls[1:]


def test_single_non_readonly_is_unchanged() -> None:
    calls = [_call("file_edit", "a")]
    allowed, skipped = _split_tool_batch(calls)
    assert allowed == calls
    assert skipped == []


def test_readonly_set_matches_p1_contract() -> None:
    assert {"file_read", "file_search", "grep", "code_search", "web_search"} == set(
        READONLY_BATCH_TOOLS
    )


def test_step_output_result_keeps_stdout_and_error_details() -> None:
    from app.core.orch_loop import _step_output_result, _tool_step_description
    from app.tools.base import ToolResult

    ok = ToolResult(
        tool="shell_exec",
        ok=True,
        data={"stdout": "DONE normal-file-search-001\n", "stderr": ""},
        message="沙箱执行完成",
    )
    assert _step_output_result("shell_exec", ok) == "DONE normal-file-search-001"
    failed = ToolResult(
        tool="shell_exec",
        ok=False,
        data={"stdout": "", "stderr": "No such file"},
        message="沙箱执行失败（退出码 1）",
    )
    text = _step_output_result("shell_exec", failed)
    assert "沙箱执行失败" in text and "No such file" in text
    other = ToolResult(tool="file_write", ok=True, data={"path": "a.txt"}, message="写入成功")
    assert _step_output_result("file_write", other) == "写入成功"
    assert _tool_step_description("shell_exec", "检查评测日志") == "检查评测日志"
    assert _tool_step_description("file_write", "检查评测日志") == "执行工具 file_write"


def test_react_prompt_injects_clarify_results(monkeypatch) -> None:
    import asyncio

    from app.core import llm
    from app.core import orchestrator as orch
    from app.schemas.internal import AgentConfig

    seen: list[object] = []

    class _FakeModel:
        def bind_tools(self, _schemas):
            return self

        async def ainvoke(self, messages):
            from langchain_core.messages import AIMessage

            seen.extend(messages)
            return AIMessage(content="ok")

    monkeypatch.setattr(llm, "build_chat_model", lambda *a, **kw: _FakeModel())
    text = asyncio.run(
        orch._call_llm_for_reply(
            AgentConfig(id=1, name="t", system_prompt="你是测试助手。"),
            [{"role": "user", "content": "做个表格"}],
            state={
                "clarify_answers": {"output_format": "Markdown 表格（中文）"},
                "clarify_assumptions": ["已跳过澄清，按默认值继续"],
                "clarify_new_intents": ["只要前三行"],
            },
        )
    )
    assert text == "ok"
    from langchain_core.messages import SystemMessage

    system = next(m for m in seen if isinstance(m, SystemMessage))
    content = str(system.content)
    assert "【用户澄清结果（已确认，按此执行）】" in content
    assert "output_format：Markdown 表格（中文）" in content
    assert "已跳过澄清" in content
    assert "只要前三行" in content


def test_readonly_call_limit_skips_extra_reads_and_forces_summary(
    monkeypatch,
) -> None:
    """单任务只读调用达到上限：后续只读调用不执行、回灌提示并强制汇总。"""
    import asyncio

    from test_orchestrator import (
        _FakeChatModel,
        _agent_config,
        _ai_text,
        _ai_tool_call,
    )

    from app.core import orchestrator as orch
    from app.core.config import settings
    from app.schemas.internal import ToolRef
    from app.tools.base import ToolResult
    from app.tools.registry import ToolRegistry, ToolSpec

    calls: list[dict] = []

    async def fake_read(**kwargs):
        calls.append(kwargs)
        return ToolResult(
            tool="file_read",
            ok=True,
            data={"path": kwargs.get("path"), "content": "x"},
            message="读取成功",
            elapsed_ms=1,
        )

    registry = ToolRegistry(
        (
            ToolSpec(
                code="file_read",
                name="文件读取",
                description="读取工作区文件",
                category="file",
                phase="P1",
                parameters={"path": "文件路径"},
                handler=fake_read,
            ),
        )
    )
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    model = _FakeChatModel(
        [
            _ai_tool_call("file_read", {"path": "ws/a.txt"}),
            _ai_tool_call("file_read", {"path": "ws/b.txt"}),
            _ai_text("基于已读信息汇总完成"),
        ]
    )
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    monkeypatch.setattr(settings, "react_max_readonly_calls_per_task", 1)

    text = asyncio.run(
        orch._call_llm_for_reply(
            _agent_config(tools=[ToolRef(id=1, tool_code="file_read", name="文件读取")]),
            [{"role": "user", "content": "读文件并汇总"}],
            workspace_path="ws",
            agent_id=1,
            task_id=None,
            state=None,
        )
    )

    assert text == "基于已读信息汇总完成"
    assert len(calls) == 1, "超过上限的只读调用不得执行"
    assert model.calls == 3, "达到上限后应强制再调一次模型做总结"
    last_seen = model.seen_messages[-1]
    assert any(
        "只读工具调用上限" in str(getattr(message, "content", ""))
        for message in last_seen
    )