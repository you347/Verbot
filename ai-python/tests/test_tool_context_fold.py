"""P6/C1 工具结果折叠与上下文水位保护（CLC-006）。

背景：百炼每轮重发整条 ``messages``，而 ReAct 循环把工具结果原样回填
（``file_read`` 单条可达 ``file_read_max_chars=20000``，``max_turns`` 默认 20），
上下文按轮次累积、没有任何裁剪。本文件覆盖两层保护：

1. 单条折叠：``_fold_tool_result`` —— 大块正文按头 60% / 尾 40% 保留，
   中段省略并**显式标注**少了多少、怎么再取（禁止静默）；
2. 总量水位：``_evict_stale_tool_messages`` —— 超限从最旧的 ToolMessage 起滑出，
   【只改内容、不删消息】（``tool_call_id`` 必须与 ``AIMessage.tool_calls`` 一一对应）。

折叠只作用于喂给模型的这一份，审计与回调链路（``trace`` / ``task_steps`` 回调）不受影响。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from app.core import orchestrator as orch
from app.core.config import settings
from app.schemas.internal import AgentConfig, ToolRef
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry, ToolSpec


def run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身（与 test_orchestrator.py 同风格；跨测试文件不互相 import）
# ---------------------------------------------------------------------------


class _FakeChatModel:
    """假 ChatOpenAI：``bind_tools`` 返回自身，按脚本依次返回响应；响应可以是可调用体。"""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.seen_sizes: list[int] = []

    def bind_tools(self, schemas: list[dict[str, Any]]):
        return self

    async def ainvoke(self, messages: list[Any]):
        self.calls += 1
        self.seen_sizes.append(sum(len(str(getattr(m, "content", "") or "")) for m in messages))
        idx = min(self.calls - 1, len(self._responses) - 1)
        item = self._responses[idx]
        return item(messages) if callable(item) else item


class _StubHandler:
    """按次序返回预置结果的工具 handler。"""

    def __init__(self, results: list[ToolResult]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls.append(kwargs)
        return self._results[min(len(self.calls) - 1, len(self._results) - 1)]


class _FakeJavaClient:
    def __init__(self) -> None:
        self.step_calls: list[tuple[int, dict[str, Any]]] = []

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.step_calls.append((task_id, kwargs))
        return {}

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_output(self, payload: Any) -> dict[str, Any]:
        return {}


def _ai_tool_call(name: str, args: dict[str, Any], call_id: str = "call_1"):
    from langchain_core.messages import AIMessage

    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )


def _ai_text(text: str):
    from langchain_core.messages import AIMessage

    return AIMessage(content=text)


def _spec(handler: Any, code: str = "file_read") -> ToolSpec:
    return ToolSpec(
        code=code,
        name="读文件",
        description="读取工作区内的文本文件。",
        category="file",
        phase="P1",
        parameters={"path": "文件路径", "page": "PDF 页码"},
        handler=handler,
    )


def _agent_config(*, max_turns: int = 5) -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=max_turns,
        temperature=0.2,
        tools=[ToolRef(id=1, tool_code="file_read", name="读文件")],
    )


def _execute_state() -> dict[str, Any]:
    return {
        "task_id": 1001,
        "agent_id": 1,
        "user_id": 7,
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "input_text": "读一下 a.txt 并总结",
        "workspace_path": "ws",
        "conversation_history": [],
        "final_output": "",
    }


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    handler: _StubHandler,
    responses: list[Any],
    code: str = "file_read",
) -> tuple[_FakeChatModel, _FakeJavaClient]:
    registry = ToolRegistry((_spec(handler, code),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    model = _FakeChatModel(responses)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: _NoopWs())
    java = _FakeJavaClient()
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: java)
    return model, java


class _NoopWs:
    async def send_to_user(self, user_id: int, event: Any) -> int:
        return 0


def _big_read(chars: int = 20000) -> ToolResult:
    body = "".join(f"第{i}行：Verbot 沙箱内的文本内容示例。\n" for i in range(1, 10000))
    return ToolResult(
        tool="file_read",
        ok=True,
        data={
            "path": "ws/a.txt",
            "ext": ".txt",
            "content": body[:chars],
            "char_count": min(chars, len(body)),
        },
        message=f"读取成功，共 {min(chars, len(body))} 字符",
        truncated=chars > 19999,
        elapsed_ms=12,
    )


# ---------------------------------------------------------------------------
# 1. 单条折叠
# ---------------------------------------------------------------------------


def test_small_result_is_not_folded() -> None:
    result = ToolResult(
        tool="file_read",
        ok=True,
        data={"path": "ws/a.txt", "content": "很短的一行"},
        message="读取成功",
    )
    text = orch._fold_tool_result(result, call_args={"path": "ws/a.txt"}, step_order=1)
    assert text == orch._tool_result_to_content(result)
    assert "已折叠" not in text


def test_soft_failure_is_never_folded() -> None:
    """失败原因只有 message 一栏，是模型下一步决策的唯一依据，不得被折叠掉。"""
    result = ToolResult(tool="file_read", ok=False, message="权限不足：" + "详细原因" * 3000)
    text = orch._fold_tool_result(result, step_order=1)
    assert "已折叠" not in text
    assert text.count("详细原因") > 1000


def test_fold_disabled_returns_original(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_context_fold_enabled", False)
    result = _big_read()
    text = orch._fold_tool_result(result, step_order=1)
    assert text == orch._tool_result_to_content(result)


def test_large_content_is_folded_and_declares_the_loss() -> None:
    result = _big_read()
    raw = orch._tool_result_to_content(result)
    text = orch._fold_tool_result(result, call_args={"path": "ws/a.txt"}, step_order=3)

    assert len(text) < len(raw) / 4, f"折叠无效：{len(raw)} → {len(text)}"
    # 禁止静默：少了多少、第几步、怎么再取，都要写在文本里
    assert "中段省略" in text
    assert f"原文 {len(raw):,} 字符" in text
    assert "审计 step_order=3" in text
    assert "重新调用 file_read" in text and "ws/a.txt" in text
    assert "不要因为看不到中段就断言内容不存在" in text
    # 定位用的元数据必须保留
    assert "字段：path=ws/a.txt" in text and "ext=.txt" in text
    # 头尾都还在（不是简单地截头）
    assert "第1行" in text and "Verbot 沙箱内的文本内容示例" in text


def test_tool_side_truncation_marked_once() -> None:
    """工具侧截断（truncated=True）与上下文折叠是两件事，各自标注、不重复折叠。"""
    result = _big_read()
    assert result.truncated
    text = orch._fold_tool_result(result, step_order=1)
    assert text.count("（工具侧已截断）") == 1
    assert text.count("已折叠") == 1
    assert "结果已截断" not in text  # 折叠路径不再输出未折叠版本的裸标记


def test_list_payload_is_folded() -> None:
    entries = [{"path": f"ws/f{i}.txt", "name": f"f{i}.txt"} for i in range(800)]
    result = ToolResult(tool="file_search", ok=True, data=entries, message="共匹配 800 项")
    raw = orch._tool_result_to_content(result)
    text = orch._fold_tool_result(result, call_args={"pattern": "*.txt"}, step_order=2)
    assert len(raw) > settings.tool_context_max_chars
    assert "—— items 开头" in text and "中段省略" in text
    assert "重新调用 file_search" in text


def test_unknown_structure_falls_back_to_payload() -> None:
    """正文不在已知字段里也必须被压住，否则单条未知结构就能击穿水位。"""
    result = ToolResult(
        tool="web_scrape",
        ok=True,
        data={"url": "https://example.com", "blob": "x" * 30000},
        message="抓取成功",
    )
    text = orch._fold_tool_result(result, call_args={"url": "https://example.com"}, step_order=1)
    assert len(text) < 6000
    assert "—— payload 开头" in text
    assert "https://example.com" in text  # 元数据仍可用来定位


def test_fold_respects_configured_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_context_max_chars", 900)
    text = orch._fold_tool_result(_big_read(), step_order=1)
    assert len(text) < 1600, f"上限 900 时折叠结果应远小于窗口，实测 {len(text)}"


# ---------------------------------------------------------------------------
# 2. 总量水位：滑出最旧的工具结果
# ---------------------------------------------------------------------------


def _tool_msgs(count: int, *, size: int = 9000):
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    messages: list[Any] = [SystemMessage(content="系统"), HumanMessage(content="用户问题")]
    for i in range(count):
        messages.append(AIMessage(content="", tool_calls=[{"name": "file_read", "args": {}, "id": f"c{i}", "type": "tool_call"}]))
        messages.append(
            ToolMessage(content=f"READ-{i}:" + "内" * size, tool_call_id=f"c{i}", name="file_read")
        )
    return messages


def test_evict_not_triggered_below_limit() -> None:
    messages = _tool_msgs(3)
    original = [str(m.content) for m in messages]
    assert orch._evict_stale_tool_messages(messages) == []
    # 默认水位 60000，27k 字符不触发
    assert [str(m.content) for m in messages] == original


def test_evict_oldest_tool_messages_keeps_everything_else() -> None:
    messages = _tool_msgs(6, size=20000)  # 约 12 万字符，远超 6 万水位
    evicted = orch._evict_stale_tool_messages(messages)

    assert evicted, "超水位必须滑出内容"
    assert len(messages) == 1 + 1 + 6 * 2, "只改内容，不删消息"
    from langchain_core.messages import ToolMessage

    tools = [m for m in messages if isinstance(m, ToolMessage)]
    assert [m.tool_call_id for m in tools] == [f"c{i}" for i in range(6)], "tool_call_id 必须原样保留"
    assert all(m.name == "file_read" for m in tools)
    assert not any("内" * 5000 in str(m.content) for m in messages[:4]), "从最旧的开始滑出"
    assert "已滑出上下文" in str(tools[0].content)
    # CLC-R1：没有账本坐标时必须明说“不可回溯”，不得把“重新调用”当成唯一方案。
    assert "不可回溯" in str(tools[0].content)
    assert "tool_result_events#" not in str(tools[0].content)
    # AI / Human / System 一个字都不动
    assert str(messages[1].content) == "用户问题"
    assert str(messages[0].content) == "系统"
    assert all(str(m.content) == "" for m in messages if type(m).__name__ == "AIMessage")


def test_evict_is_idempotent_and_reports_volume_drop() -> None:
    messages = _tool_msgs(6, size=20000)
    first = orch._evict_stale_tool_messages(messages)
    total_after = sum(len(str(m.content)) for m in messages)
    second = orch._evict_stale_tool_messages(messages)

    assert first and second == [], "已滑出的行不得二次滑出"
    assert total_after < 60000, f"滑出后应回到水位以下，实测 {total_after}"


def test_evict_leaves_short_tool_messages_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    from langchain_core.messages import ToolMessage

    monkeypatch.setattr(settings, "react_context_max_chars", 100)  # 强制进入滑出流程
    messages = _tool_msgs(2, size=120)  # 每条都不到 200 字符，不值得滑出
    assert orch._evict_stale_tool_messages(messages) == []
    assert all("已滑出上下文" not in str(m.content) for m in messages if isinstance(m, ToolMessage))


# ---------------------------------------------------------------------------
# 3. 集成：折叠与滑出真的作用在进模型的 messages 上
# ---------------------------------------------------------------------------


def test_execute_node_folds_before_sending_to_model(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _StubHandler([_big_read()])
    captured: dict[str, Any] = {}

    def _inspect(messages: list[Any]):
        from langchain_core.messages import ToolMessage

        tools = [m for m in messages if isinstance(m, ToolMessage)]
        captured["tool_text"] = str(tools[-1].content) if tools else ""
        captured["sizes"] = sum(len(str(getattr(m, "content", "") or "")) for m in messages)
        return _ai_text("读完了")

    model, java = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_read", {"path": "a.txt"}), _inspect],
    )
    out = run(orch.execute_node(_execute_state()))

    assert out["final_output"] == "读完了"
    assert "已折叠" in captured["tool_text"]
    assert captured["sizes"] < 12000, f"进模型的总量应被压住，实测 {captured['sizes']}"
    assert java.step_calls, "工具执行仍要回调 task_step"


def test_execute_node_audit_payload_is_unchanged_by_fold(monkeypatch: pytest.MonkeyPatch) -> None:
    """折叠不得改动回调审计字段：``output_result`` 至今只存 ``result.message``。

    这是 P6/C1 的未闭合项（原文入账属 A1 事件账本），此处把**现状**钉成断言，
    防止有人误以为折叠后原文进了 task_steps。
    """
    big = _big_read()
    handler = _StubHandler([big])
    model, java = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_read", {"path": "a.txt"}), _ai_text("好了")],
    )
    run(orch.execute_node(_execute_state()))

    _, kwargs = java.step_calls[0]
    assert kwargs["output_result"] == big.message
    assert "content" not in str(kwargs["output_result"])


def test_execute_node_evicts_when_loop_accumulates(monkeypatch: pytest.MonkeyPatch) -> None:
    """单条已折叠仍可能因轮次累积打满窗口 —— 水位保护必须接住。"""
    monkeypatch.setattr(settings, "tool_context_max_chars", 4000)
    monkeypatch.setattr(settings, "react_context_max_chars", 9000)
    handler = _StubHandler([_big_read(), _big_read(), _big_read(), _big_read()])

    def _turn(call_id: str, path: str):
        return _ai_tool_call("file_read", {"path": path}, call_id=call_id)

    sizes: list[int] = []

    def _inspect(messages: list[Any]):
        sizes.append(sum(len(str(getattr(m, "content", "") or "")) for m in messages))
        return _ai_text("四次读完了")

    _model, _java = _wire(
        monkeypatch,
        handler=handler,
        responses=[
            # 每轮读不同文件：同参只读会被复用结果（只执行一次），压不出累积水位
            _turn("c0", "a.txt"),
            _turn("c1", "b.txt"),
            _turn("c2", "c.txt"),
            _turn("c3", "d.txt"),
            lambda messages: _inspect(messages),
        ],
    )
    state = _execute_state()
    state["agent_config"] = _agent_config(max_turns=6)
    out = run(orch.execute_node(state))

    assert out["final_output"] == "四次读完了"
    assert len(sizes) == 1 and handler.calls and len(handler.calls) == 4
    assert sizes[0] < 14000, f"最后一轮发送前总量应被水位压住，实测 {sizes[0]}"
