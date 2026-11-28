"""R-01 工具执行内核定向测试：异常矩阵 / 超时 / 熔断 / 日志脱敏 / R-07P 尾项。

依据 ``doc/电子规划/ag/cards/R-01-TOOL-KERNEL.md`` 验收 V-2/V-3/V-5：

- 工具抛 ``ApiError`` / ``ToolBlockedError`` / ``FileTypeBlockedError`` / 未知异常 /
  ``TimeoutError`` → ``ToolResult(ok=False)`` 回灌，任务不 error；
- ``CancelledError`` / ``MandateRevokedError`` 原样上抛；
- ``PathNotAllowedError`` 保留专用文案；
- 同 ``(tool, args)`` 连续失败 3 次 → 退出循环并输出「工具不可用」汇总；
- 写工具软失败 → 写后校验记 failed（完成闸不得 done）；
- 每工具超时（0 = 关）；日志参数只记键名/长度/hash8，root 过滤器脱敏 ticket/token；
- R-07P 尾项：``report_usage(run_id=..., usage_metadata=...)``，cache 缺失为 null 不写 0。

运行：``py -3.14 -m pytest tests/test_tool_kernel.py -q``
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.safety.sandbox_guard import PathNotAllowedError, ToolBlockedError  # noqa: E402
from app.schemas.callback import CallbackUsageRequest  # noqa: E402
from app.schemas.common import ApiError, ErrorCode, FileTypeBlockedError  # noqa: E402
from app.tools.base import ToolResult  # noqa: E402
from app.tools.context import (  # noqa: E402
    ToolTimeoutError,
    ensure_root_credential_redaction,
    safe_args_for_log,
)
from app.tools.registry import ToolRegistry, ToolSpec  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身（不依赖真实 LLM / Java）
# ---------------------------------------------------------------------------


class _FakeConnectionManager:
    def __init__(self) -> None:
        self.sent: list[tuple[int, Any]] = []

    async def send_to_user(self, user_id: int, event: Any) -> int:
        self.sent.append((user_id, event))
        return 0


class _FakeChatModel:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.seen_messages: list[list[Any]] = []
        self.bound_schemas: Optional[list[dict[str, Any]]] = None

    def bind_tools(self, schemas: list[dict[str, Any]]):
        self.bound_schemas = schemas
        return self

    async def ainvoke(self, messages: list[Any]):
        self.calls += 1
        self.seen_messages.append(list(messages))
        idx = min(self.calls - 1, len(self._responses) - 1)
        item = self._responses[idx]
        return item(messages) if callable(item) else item


class _SpyHandler:
    """假的工具 handler：记录入参，可返回结果或抛异常。"""

    def __init__(self, *, result: Optional[ToolResult] = None, exc: Optional[BaseException] = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._result = result
        self._exc = exc

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls.append(kwargs)
        if self._exc is not None:
            raise self._exc
        assert self._result is not None
        return self._result


class _SlowHandler:
    def __init__(self, delay: float, result: ToolResult) -> None:
        self.delay = delay
        self.result = result
        self.calls = 0

    async def __call__(self, **kwargs: Any) -> ToolResult:
        self.calls += 1
        await asyncio.sleep(self.delay)
        return self.result


class _FakeJavaClient:
    def __init__(self) -> None:
        self.step_calls: list[tuple[int, dict[str, Any]]] = []
        self.output_calls: list[Any] = []
        self.usage_calls: list[tuple[Any, dict[str, Any]]] = []

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        self.step_calls.append((task_id, kwargs))
        return {}

    async def report_conversation(self, payload: Any) -> dict[str, Any]:
        return {}

    async def report_output(self, payload: Any) -> dict[str, Any]:
        self.output_calls.append(payload)
        return {}

    async def report_usage(self, payload: Any, **kwargs: Any) -> dict[str, Any]:
        self.usage_calls.append((payload, kwargs))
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


def _spec(code: str, handler: Any) -> ToolSpec:
    parameters = {
        "file_search": {"path": "根", "pattern": "模式", "recursive": "递归"},
        "file_write": {"path": "路径", "content": "内容", "mode": "模式"},
    }.get(code, {"path": "路径", "pattern": "模式"})
    return ToolSpec(
        code=code,
        name=code,
        description="测试工具",
        category="file",
        phase="P1",
        parameters=parameters,
        handler=handler,
    )


def _state(*, tool_code: str = "file_search", max_turns: int = 5) -> dict[str, Any]:
    from app.schemas.internal import AgentConfig, SkillRef

    agent_config = AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=max_turns,
        temperature=0.2,
        skills=[SkillRef(id=1, skill_code=tool_code, name=tool_code)],
    )
    return {
        "task_id": 20001,
        "agent_id": 1,
        "user_id": 7,
        "command_mode": "goal",
        "agent_config": agent_config,
        "input_text": "执行测试工具",
        "workspace_path": "ws",
        "conversation_history": [],
        "final_output": "",
        "run_id": "run-kernel-test",
    }


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    handler: Any,
    responses: list[Any],
    tool_code: str = "file_search",
    max_turns: int = 5,
) -> tuple[_FakeChatModel, _FakeJavaClient, dict[str, Any]]:
    registry = ToolRegistry((_spec(tool_code, handler),))
    monkeypatch.setattr("app.tools.registry.get_tool_registry", lambda: registry)
    fake_model = _FakeChatModel(responses)
    monkeypatch.setattr("app.core.llm.build_chat_model", lambda role="chat", **kw: fake_model)
    manager = _FakeConnectionManager()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)
    fake_java = _FakeJavaClient()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: fake_java
    )
    return fake_model, fake_java, _state(tool_code=tool_code, max_turns=max_turns)


def _tool_messages(fake_model: _FakeChatModel) -> list[Any]:
    return [
        message
        for message in fake_model.seen_messages[-1]
        if type(message).__name__ == "ToolMessage"
    ]


# ---------------------------------------------------------------------------
# V-2：异常矩阵（软失败，不杀任务）
# ---------------------------------------------------------------------------

_SOFT_FAIL_CASES = [
    (ApiError(ErrorCode.FORBIDDEN, "无权限访问", http_status=403), "40301"),
    (ToolBlockedError("file_search", "P2 阶段开放"), "安全门禁拒绝"),
    (FileTypeBlockedError(".exe", mode="read"), "安全门禁拒绝"),
    (RuntimeError("boom"), "RuntimeError"),
    (TimeoutError("handler self timeout"), "TimeoutError"),
]


@pytest.mark.parametrize("exc, expected", _SOFT_FAIL_CASES)
def test_tool_exceptions_become_soft_failures(
    monkeypatch: pytest.MonkeyPatch, exc: BaseException, expected: str
) -> None:
    """工具异常 → ToolResult(ok=False) 回灌；任务不进入 error。"""
    handler = _SpyHandler(exc=exc)
    fake_model, fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_search", {"path": "ws", "pattern": "*"}), _ai_text("已降级处理")],
    )

    out = run(orch.execute_node(state))

    assert out["final_output"] == "已降级处理"
    assert out["tool_trace"] and out["tool_trace"][0]["ok"] is False
    assert expected in out["tool_trace"][0]["message"]
    assert expected in _tool_messages(fake_model)[-1].content
    # step 落库为 error，而不是整任务 error
    assert fake_java.step_calls and fake_java.step_calls[0][1]["status"] == "error"


def test_path_not_allowed_keeps_dedicated_message(monkeypatch: pytest.MonkeyPatch) -> None:
    """PathNotAllowedError 保留「路径被拒绝 + 工作区根目录」专用文案（模型自纠用）。"""
    handler = _SpyHandler(exc=PathNotAllowedError("../escape.txt"))
    fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[
            _ai_tool_call("file_search", {"path": "../escape.txt", "pattern": "*"}),
            _ai_text("路径不对，我改用工作区内路径。"),
        ],
    )

    out = run(orch.execute_node(state))

    assert out["final_output"] == "路径不对，我改用工作区内路径。"
    content = _tool_messages(fake_model)[-1].content
    assert "路径被拒绝" in content and "工作区根目录是" in content


def test_cancelled_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    """取消必须能打断任务：CancelledError 不得降级成软失败。"""
    handler = _SpyHandler(exc=asyncio.CancelledError())
    _fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_search", {"path": "ws", "pattern": "*"})],
    )
    with pytest.raises(asyncio.CancelledError):
        run(orch.execute_node(state))


def test_mandate_revoked_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    """撤权必须上抛交给 _handle_task_error，不得被工具软失败吞掉。"""
    handler = _SpyHandler(exc=orch.MandateRevokedError("任务授权已撤销：test"))
    _fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_search", {"path": "ws", "pattern": "*"})],
    )
    with pytest.raises(orch.MandateRevokedError):
        run(orch.execute_node(state))


def test_write_soft_failure_marks_verification_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    """写工具软失败 → 写后校验记 failed，完成闸不得 done。"""
    handler = _SpyHandler(exc=RuntimeError("disk full"))
    _fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        tool_code="file_write",
        responses=[
            _ai_tool_call("file_write", {"path": "ws/a.txt", "content": "x"}),
            _ai_text("写入没成功，我会说明原因。"),
        ],
    )

    out = run(orch.execute_node(state))

    blockers = out["verification_blockers"]
    assert blockers and blockers[0]["tool"] == "file_write" and blockers[0]["status"] == "failed"
    assert "⚠️" in out["final_output"]


# ---------------------------------------------------------------------------
# V-3：同 (tool, args) 连续失败 3 次熔断
# ---------------------------------------------------------------------------


def test_same_tool_args_three_failures_stop_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = _SpyHandler(exc=RuntimeError("always broken"))
    fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[lambda messages: _ai_tool_call("file_search", {"path": "ws", "pattern": "*"})],
        max_turns=10,
    )

    out = run(orch.execute_node(state))

    assert len(handler.calls) == 3  # 第三次后熔断，不再执行
    assert fake_model.calls == 3  # 提前退出 ReAct 循环（无第 4 轮 LLM）
    assert "不可用" in out["final_output"]
    assert "连续 3 次" in out["final_output"]


# ---------------------------------------------------------------------------
# C：每工具超时（0 = 关）
# ---------------------------------------------------------------------------


def test_tool_timeout_soft_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_timeout_seconds", '{"file_search": 0.05}')
    handler = _SlowHandler(
        0.5,
        ToolResult(tool="file_search", ok=True, data=[], message="ok"),
    )
    fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_search", {"path": "ws", "pattern": "*"}), _ai_text("超时了")],
    )

    out = run(orch.execute_node(state))

    assert out["final_output"] == "超时了"
    assert out["tool_trace"][0]["ok"] is False
    assert "超时" in out["tool_trace"][0]["message"]


def test_tool_timeout_zero_disables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "tool_timeout_seconds", '{"file_search": 0}')
    handler = _SlowHandler(
        0.05,
        ToolResult(tool="file_search", ok=True, data=[], message="ok"),
    )
    fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler,
        responses=[_ai_tool_call("file_search", {"path": "ws", "pattern": "*"}), _ai_text("完成")],
    )

    out = run(orch.execute_node(state))

    assert out["tool_trace"][0]["ok"] is True


# ---------------------------------------------------------------------------
# D：日志脱敏
# ---------------------------------------------------------------------------


def test_safe_args_for_log_never_contains_values() -> None:
    rendered = safe_args_for_log(
        {
            "content": "TOPSECRET-BODY",
            "command": "curl http://x/?token=SECRET",
            "url": "https://example.com/?q=secret",
            "path": "ws/a.txt",
            "page": 2,
        }
    )
    text = repr(rendered)
    assert "TOPSECRET-BODY" not in text
    assert "SECRET" not in text
    assert "ws/a.txt" not in text  # 路径也只留 hash8
    assert set(rendered) == {"content", "command", "url", "path", "page"}
    assert rendered["content"]["len"] == len("TOPSECRET-BODY")
    assert len(rendered["content"]["hash8"]) == 8
    assert rendered["page"] == {"type": "int"}


def test_no_tool_args_in_info_logs(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """file_write 正文不得出现在 INFO 日志（只记键名/len/hash8）。"""
    secret = "SUPER-SECRET-BODY-1234567890"
    handler = _SpyHandler(
        result=ToolResult(tool="file_write", ok=True, data=None, message="写入成功")
    )
    handler_calls = handler
    _fake_model, _fake_java, state = _wire(
        monkeypatch,
        handler=handler_calls,
        tool_code="file_write",
        responses=[
            _ai_tool_call("file_write", {"path": "ws/a.txt", "content": secret}),
            _ai_text("完成"),
        ],
    )

    with caplog.at_level(logging.INFO):
        run(orch.execute_node(state))

    assert secret not in caplog.text
    assert "hash8" in caplog.text  # 只保留指纹


def test_root_filter_redacts_ticket_and_token(caplog: pytest.LogCaptureFixture) -> None:
    ensure_root_credential_redaction()
    with caplog.at_level(logging.WARNING):
        logging.getLogger().warning(
            "ws connect /ws/agent_status?ticket=TICKET-SECRET&token=TOKEN-SECRET"
        )
    assert "TICKET-SECRET" not in caplog.text
    assert "TOKEN-SECRET" not in caplog.text
    assert "<redacted>" in caplog.text


# ---------------------------------------------------------------------------
# B：_tool_result_to_content 保留 error_code / 结构化 data
# ---------------------------------------------------------------------------


def test_tool_result_to_content_keeps_error_code_and_data() -> None:
    result = ToolResult(
        tool="file_write",
        ok=False,
        error_code="tool_error",
        message="工具执行失败：RuntimeError",
        data={"error_code": 40301, "http_status": 403},
    )
    text = orch._tool_result_to_content(result)
    assert "错误码：tool_error" in text
    assert "结构化数据：" in text and "40301" in text


# ---------------------------------------------------------------------------
# F：R-07P 尾项（run_id / usage_metadata / cache 缺失不写 0）
# ---------------------------------------------------------------------------


def _ai_usage(**usage: Any) -> Any:
    return SimpleNamespace(
        usage_metadata=usage, response_metadata={"model_name": "qwen-plus"}
    )


def test_report_llm_usage_forwards_run_id_and_usage_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _FakeJavaClient()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: client
    )
    usage = {
        "input_tokens": 100,
        "output_tokens": 20,
        "input_token_details": {"cached_tokens": 64, "cache_creation_input_tokens": 8},
    }
    run(
        orch._report_llm_usage_from_message(
            _ai_usage(**usage), fallback_model="qwen-plus", task_id=11, run_id="run-9"
        )
    )

    assert client.usage_calls, "report_usage 未被调用"
    payload, kwargs = client.usage_calls[0]
    assert payload.run_id == "run-9"
    assert kwargs["run_id"] == "run-9"
    assert kwargs["usage_metadata"] == usage
    assert payload.cached_input_tokens is None  # 模型只透传，不在这层解析


def test_report_llm_usage_missing_run_id_warns_without_faking(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = _FakeJavaClient()
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: client
    )
    with caplog.at_level(logging.WARNING):
        run(
            orch._report_llm_usage_from_message(
                _ai_usage(input_tokens=1, output_tokens=1),
                fallback_model="qwen-plus",
                task_id=11,
            )
        )
    assert any("缺少 run_id" in record.getMessage() for record in caplog.records)
    _payload, kwargs = client.usage_calls[0]
    assert kwargs["run_id"] is None  # 不伪造


def test_usage_request_cache_fields_default_null_not_zero() -> None:
    dumped = CallbackUsageRequest(model_name="qwen-plus").model_dump(exclude_none=True)
    for key in (
        "cached_input_tokens",
        "cache_creation_input_tokens",
        "cache_report_status",
        "tool_cache_hits",
        "run_id",
    ):
        assert key not in dumped  # None 不序列化，更不会变成 0

    full = CallbackUsageRequest(
        model_name="qwen-plus",
        run_id="run-1",
        cached_input_tokens=0,  # 显式的 0 是实测值，必须保留
        cache_creation_input_tokens=None,
        cache_report_status="unsupported",
        tool_cache_hits=None,
    )
    body = full.model_dump(exclude_none=True)
    assert body["run_id"] == "run-1"
    assert body["cached_input_tokens"] == 0
    assert "cache_creation_input_tokens" not in body
    assert body["cache_report_status"] == "unsupported"
    assert "tool_cache_hits" not in body