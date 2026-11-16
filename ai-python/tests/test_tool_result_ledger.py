"""P6/A1 工具结果入账（CLC「压缩即负债、负债可偿还」）。

P6/C1 的折叠只作用于「喂给模型的那一份」：被折掉的中段不可逆丢弃，被滑出的整条
更是直接没了。账本要求这份负债【可偿还】，所以未折叠原文必须先交 Java 写入
``tool_result_events``，再由折叠脚注引用行 id。

本文件覆盖三条因果链：

1. 【入账的是原文】送出去的 ``content`` 必须等于未折叠正文，且不带任何折叠标记；
2. 【脚注不撒谎】Java 回了 id 才写「已入账 #id」，失败/未启用/不该入账都写「未入账」；
3. 【指针跟着负债走】滑出（evict）把正文整条丢掉时，脚注里的账本坐标必须抄进占位文本。

测试替身与 ``test_tool_context_fold.py`` 同风格（跨测试文件不互相 import）。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from app.core import orchestrator as orch
from app.core.config import settings
from app.schemas.callback import CallbackToolResultRequest
from app.schemas.internal import AgentConfig, SkillRef
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry, ToolSpec


def run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeChatModel:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def bind_tools(self, schemas: list[dict[str, Any]]):
        return self

    async def ainvoke(self, messages: list[Any]):
        self.calls += 1
        idx = min(self.calls - 1, len(self._responses) - 1)
        item = self._responses[idx]
        return item(messages) if callable(item) else item


class _StubHandler:
    def __init__(self, results: list[ToolResult]) -> None:
        self._results = list(results)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls.append(kwargs)
        return self._results[min(len(self.calls) - 1, len(self._results) - 1)]


class _FakeJavaClient:
    """只记录工具结果入账的假客户端；``ledger_id=None`` 表示 Java 没回行 id。"""

    def __init__(self, *, ledger_id: Optional[int] = 77, raises: bool = False) -> None:
        self.ledger_calls: list[tuple[int, dict[str, Any]]] = []
        self._ledger_id = ledger_id
        self._raises = raises

    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_output(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_tool_result(self, task_id: int, **kwargs: Any) -> Optional[int]:
        self.ledger_calls.append((task_id, kwargs))
        if self._raises:
            raise RuntimeError("Java 不可达")
        return self._ledger_id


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
        parameters={"path": "文件路径"},
        handler=handler,
    )


def _agent_config(*, max_turns: int = 5) -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=max_turns,
        temperature=0.2,
        skills=[SkillRef(id=1, skill_code="file_read", name="读文件")],
    )


def _execute_state(**extra: Any) -> dict[str, Any]:
    state = {
        "task_id": 1001,
        "agent_id": 1,
        "user_id": 7,
        "run_id": "2f1c9a10-0000-4000-8000-000000000001",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "input_text": "读一下 a.txt 并总结",
        "workspace_path": "ws",
        "conversation_history": [],
        "final_output": "",
    }
    state.update(extra)
    return state


class _NoopWs:
    async def send_to_user(self, user_id: int, event: Any) -> int:
        return 0


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    handler: _StubHandler,
    responses: list[Any],
    java: _FakeJavaClient,
    code: str = "file_read",
) -> _FakeJavaClient:
    registry = ToolRegistry((_spec(handler, code),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    model = _FakeChatModel(responses)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: model)
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: _NoopWs())
    monkeypatch.setattr("app.services.java_callback.get_java_callback_client", lambda: java)
    return java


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


def _one_tool_round(
    monkeypatch: pytest.MonkeyPatch,
    result: ToolResult,
    *,
    java: Optional[_FakeJavaClient] = None,
    call_id: str = "call_1",
    state: Optional[dict[str, Any]] = None,
) -> tuple[_FakeJavaClient, list[Any]]:
    """跑一轮「模型要求调用工具 → 工具返回 result → 模型收口」，返回假客户端与消息列表。"""
    handler = _StubHandler([result])
    client = java if java is not None else _FakeJavaClient()
    sent: list[Any] = []

    def _capture(messages: list[Any]):
        sent.append(list(messages))
        return _ai_text("已读完")

    _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_read", {"path": "ws/a.txt"}, call_id), _capture],
        java=client,
    )
    run(orch.execute_node(state if state is not None else _execute_state()))
    return client, sent


# ---------------------------------------------------------------------------
# 1) 入账的是【未折叠原文】
# ---------------------------------------------------------------------------


def test_ledger_payload_is_the_unfolded_original(monkeypatch: pytest.MonkeyPatch) -> None:
    result = _big_read()
    client, _ = _one_tool_round(monkeypatch, result)

    assert len(client.ledger_calls) == 1, "一条长结果应恰好入账一次"
    task_id, kwargs = client.ledger_calls[0]
    assert task_id == 1001
    content = kwargs["content"]
    # 关键断言：入账正文与未折叠正文逐字符相等，且不含任何折叠标记。
    assert content == orch._tool_result_to_content(result)
    assert "已折叠" not in content and "中段省略" not in content
    assert kwargs["char_count"] == len(content)
    assert kwargs["status"] == "done"
    assert kwargs["tool"] == "file_read"
    assert kwargs["tool_call_id"] == "call_1"
    assert kwargs["run_id"] == "2f1c9a10-0000-4000-8000-000000000001"
    assert kwargs["duration_ms"] == result.elapsed_ms


def test_ledger_payload_matches_contract_fields() -> None:
    """入账载荷必须能被契约模型按 snake_case 字段接住（不新造字段名）。"""
    payload = CallbackToolResultRequest(
        step_order=3,
        tool="file_read",
        tool_call_id="call_1",
        status="done",
        content="x",
        char_count=1,
    )
    assert set(payload.model_dump(exclude_none=True)) == {
        "step_order",
        "tool",
        "tool_call_id",
        "status",
        "content",
        "char_count",
    }


def test_ledger_rejects_unknown_status() -> None:
    """状态只接受 done/error：未执行的两条拒绝路径没有正文，不入账。"""
    with pytest.raises(Exception):
        CallbackToolResultRequest(
            step_order=1, tool="file_read", tool_call_id="c", status="pending", content="x"
        )


# ---------------------------------------------------------------------------
# 2) 脚注不撒谎
# ---------------------------------------------------------------------------


def test_fold_footer_cites_ledger_row(monkeypatch: pytest.MonkeyPatch) -> None:
    client, sent = _one_tool_round(monkeypatch, _big_read())
    tool_message = [m for m in sent[-1] if type(m).__name__ == "ToolMessage"][-1]
    assert "tool_result_events#77" in str(tool_message.content)
    assert "未入账" not in str(tool_message.content)


def test_ledger_failure_downgrades_footer_without_breaking_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, sent = _one_tool_round(
        monkeypatch, _big_read(), java=_FakeJavaClient(raises=True)
    )
    tool_message = [m for m in sent[-1] if type(m).__name__ == "ToolMessage"][-1]
    text = str(tool_message.content)
    assert "已折叠" in text, "入账失败不得影响折叠本身"
    assert "未入账" in text and "tool_result_events#" not in text
    assert len(client.ledger_calls) == 1


def test_missing_ledger_id_still_reports_unfiled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Java 回了 200 但 data 为空：不得凭空造一个坐标出来。"""
    _, sent = _one_tool_round(monkeypatch, _big_read(), java=_FakeJavaClient(ledger_id=None))
    tool_message = [m for m in sent[-1] if type(m).__name__ == "ToolMessage"][-1]
    assert "未入账" in str(tool_message.content)


def test_ledger_disabled_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_ledger_enabled", False)
    client, sent = _one_tool_round(monkeypatch, _big_read())
    assert client.ledger_calls == []
    tool_message = [m for m in sent[-1] if type(m).__name__ == "ToolMessage"][-1]
    assert "未入账" in str(tool_message.content)


# ---------------------------------------------------------------------------
# 3) 入账门槛：只有「会被压掉」的正文才值得入账
# ---------------------------------------------------------------------------


def test_short_result_is_not_ledgered(monkeypatch: pytest.MonkeyPatch) -> None:
    """既不会被折叠（阈值 4000）也不会被滑出（≤200 跳过）的短正文，没有负债就不必记账。"""
    short = ToolResult(tool="file_read", ok=True, data={"path": "ws/a.txt"}, message="读取成功")
    client, _ = _one_tool_round(monkeypatch, short)
    assert client.ledger_calls == []


def test_error_result_is_ledgered_but_not_folded(monkeypatch: pytest.MonkeyPatch) -> None:
    """软性失败的长正文不会被折叠，但会被滑出 —— 同样要入账，状态记 error。

    用 ``file_read`` 而非 ``shell_exec``：后者是高风险工具，走操作许可分支，
    与「失败正文也要有副本」这条因果链无关。
    """
    long_message = "读取失败：编码无法识别，已尝试 " + "utf-8/gbk/big5/bom。" * 80
    result = ToolResult(tool="file_read", ok=False, data=None, message=long_message, elapsed_ms=5)
    client, _ = _one_tool_round(monkeypatch, result)

    assert len(client.ledger_calls) == 1
    assert client.ledger_calls[0][1]["status"] == "error"
    assert client.ledger_calls[0][1]["content"] == orch._tool_result_to_content(result)
    assert "已折叠" not in client.ledger_calls[0][1]["content"], "软性失败不参与折叠"


def test_should_ledger_threshold_is_the_eviction_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """门槛与 _evict_stale_tool_messages 的 200 字符下限对齐：可被压掉才需要副本。"""
    monkeypatch.setattr(settings, "tool_ledger_enabled", True)
    monkeypatch.setattr(settings, "tool_ledger_min_chars", 200)
    assert not orch._should_ledger_tool_result("x" * 200)
    assert orch._should_ledger_tool_result("x" * 201)


# ---------------------------------------------------------------------------
# 4) 指针跟着负债走：滑出后仍可回溯
# ---------------------------------------------------------------------------


def _tool_message(content: str, call_id: str):
    from langchain_core.messages import ToolMessage

    return ToolMessage(content=content, tool_call_id=call_id, name="file_read")


def test_eviction_keeps_the_ledger_pointer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "react_context_max_chars", 100)
    folded = (
        "[工具 file_read 成功] 读取成功\n"
        + "正文" * 300
        + "\n（已折叠：原文 20,000 字符 → 本条上限 4,000 字符，审计 step_order=2，"
        "原文已入账 tool_result_events#42；需要完整内容请重新调用 file_read({})。）"
    )
    messages = [_tool_message(folded, "call_1")]
    orch._evict_stale_tool_messages(messages)

    stub = str(messages[0].content)
    assert stub.startswith(orch._TOOL_EVICTED_PREFIX)
    assert "tool_result_events#42" in stub, "滑出不得丢掉唯一的回溯线索（CLC-010）"


def test_eviction_says_unfiled_when_there_is_no_row(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "react_context_max_chars", 100)
    messages = [_tool_message("正文" * 300, "call_1")]
    orch._evict_stale_tool_messages(messages)
    stub = str(messages[0].content)
    assert "未入账" in stub and "tool_result_events#" not in stub


# ---------------------------------------------------------------------------
# 5) 回调客户端：从统一响应体里取行 id
# ---------------------------------------------------------------------------


def test_report_tool_result_extracts_ledger_id_from_response() -> None:
    import asyncio

    from app.services.java_callback import JavaCallbackClient

    captured: dict[str, Any] = {}

    class _Stub(JavaCallbackClient):
        def __init__(self) -> None:  # 不起 httpx 客户端
            pass

        async def _request(self, method, path, **kwargs):  # noqa: ANN001
            captured["method"], captured["path"] = method, path
            captured["body"] = kwargs.get("json_body")
            return {"code": 0, "message": "成功", "data": 42}

    client = _Stub()
    ledger_id = asyncio.run(
        client.report_tool_result(
            1001,
            step_order=1,
            tool="file_read",
            tool_call_id="call_1",
            status="done",
            content="正文",
            char_count=2,
            run_id="run-1",
        )
    )
    assert ledger_id == 42
    assert captured["method"] == "POST"
    assert captured["path"] == "/api/v1/callback/tasks/1001/tool-results"
    body = captured["body"]
    assert body["step_order"] == 1 and body["tool_call_id"] == "call_1"
    assert "task_id" not in body, "task_id 在路径里，请求体不重复携带"


def test_report_tool_result_without_data_returns_none() -> None:
    import asyncio

    from app.services.java_callback import JavaCallbackClient

    class _Stub(JavaCallbackClient):
        def __init__(self) -> None:
            pass

        async def _request(self, method, path, **kwargs):  # noqa: ANN001
            return {"code": 0, "message": "成功"}

    assert asyncio.run(
        _Stub().report_tool_result(
            1, step_order=1, tool="file_read", tool_call_id="c", status="done", content="x"
        )
    ) is None
