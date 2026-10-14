"""M1-B · 自然语言创建 Agent 单测（提示词 + 结构化定义 + 兜底）。

约定
----
- **全程 mock LLM**：不向百炼发任何真实请求、不消耗额度。
  做法：monkeypatch ``app.core.llm.build_chat_model``，返回假模型，
  其 ``with_structured_output(...).ainvoke(...)`` 按预设队列返回
  ``include_raw`` 结构（dict）或抛异常。
- 不连 MySQL / Redis：本模块与数据库无关（draft 仅草稿、不落库）。
"""

from __future__ import annotations

import ast
import asyncio
import inspect
from typing import Any

import pytest

from app.core.prompts import agent_define as prompt_mod
from app.core.prompts.agent_define import (
    AgentDraftDefinition,
    AgentDraftIOSchema,
    build_agent_define_system_prompt,
    build_fallback_draft,
    normalize_draft,
)
from app.routers import agent_draft as draft_mod
from app.routers.agent_draft import generate_agent_draft


# ---------------------------------------------------------------------------
# 测试基础设施：假 LLM
# ---------------------------------------------------------------------------
class _FakeStructured:
    """假的结构化输出 runnable，按队列依次返回/抛错。"""

    def __init__(self, queue: list[Any], captured: dict[str, Any]) -> None:
        self._queue = queue
        self._captured = captured

    async def ainvoke(self, messages: list[Any]) -> Any:
        self._captured.setdefault("invocations", []).append(messages)
        item = self._queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _FakeModel:
    def __init__(self, queue: list[Any], captured: dict[str, Any]) -> None:
        self._queue = queue
        self._captured = captured

    def with_structured_output(self, schema: Any, **kwargs: Any) -> _FakeStructured:
        self._captured["schema"] = schema
        self._captured["structured_kwargs"] = kwargs
        return _FakeStructured(self._queue, self._captured)


def _install_fake_llm(
    monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]
) -> tuple[list[Any], dict[str, Any]]:
    queue = list(outcomes)
    captured: dict[str, Any] = {}

    def fake_build(role: str = "chat", *, temperature: float = 0.7, **overrides: Any) -> _FakeModel:
        captured["role"] = role
        captured["temperature"] = temperature
        captured["overrides"] = overrides
        return _FakeModel(queue, captured)

    monkeypatch.setattr("app.core.llm.build_chat_model", fake_build)
    return queue, captured


def _ok(draft: AgentDraftDefinition) -> dict[str, Any]:
    return {"parsed": draft, "parsing_error": None, "raw": None}


def _parse_fail() -> dict[str, Any]:
    return {"parsed": None, "parsing_error": ValueError("invalid json"), "raw": None}


def _sample_draft() -> AgentDraftDefinition:
    return AgentDraftDefinition(
        name="财务分析助手",
        duty="负责财务报表分析与结论输出",
        capabilities=["financial_analysis", "report_writing"],
        boundaries=["不做投资建议"],
        tools=["file_read"],
        memory_scope="private",
        comm_permissions={"can_request": ["*"]},
        io_schema=AgentDraftIOSchema(
            input={"type": "object", "properties": {"period": {"type": "string"}}},
            output={"type": "object", "properties": {"summary": {"type": "string"}}},
        ),
        done_conditions=["产出含来源的结论"],
        error_policy="数据缺失时请求补充",
    )


def _run(coro: Any) -> tuple[AgentDraftDefinition, bool]:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 提示词模板
# ---------------------------------------------------------------------------
def test_prompt_contains_all_contract_fields() -> None:
    prompt = build_agent_define_system_prompt("帮我做一个财务分析助手")
    for field in (
        "name", "duty", "capabilities", "boundaries", "tools",
        "memory_scope", "comm_permissions", "io_schema",
        "done_conditions", "error_policy",
    ):
        assert field in prompt
    assert "input" in prompt and "output" in prompt


def test_prompt_includes_retry_hint_only_on_retry() -> None:
    assert "重试提示" not in build_agent_define_system_prompt("x")
    assert "重试提示" in build_agent_define_system_prompt("x", retry_hint=True)


def test_prompt_localization_hint() -> None:
    assert "中文" in build_agent_define_system_prompt("x", language="zh")
    assert "English" in build_agent_define_system_prompt("x", language="en")


# ---------------------------------------------------------------------------
# 兜底草稿 / 归一化（纯函数）
# ---------------------------------------------------------------------------
def test_fallback_draft_always_has_io_schema() -> None:
    draft = build_fallback_draft("帮我做一个财务分析助手")
    assert draft.name
    assert draft.duty == "帮我做一个财务分析助手"
    assert isinstance(draft.io_schema.input, dict) and draft.io_schema.input
    assert isinstance(draft.io_schema.output, dict) and draft.io_schema.output


def test_fallback_draft_name_from_description() -> None:
    draft = build_fallback_draft("代码审查助手")
    assert draft.name == "代码审查助手"


def test_normalize_fills_missing_io_schema_and_name() -> None:
    parsed = AgentDraftDefinition(name="", duty="", io_schema=AgentDraftIOSchema())
    draft = normalize_draft(parsed, "岗位：测试工程师")
    assert draft.name  # 由描述派生
    assert draft.duty == "岗位：测试工程师"
    assert draft.io_schema.input and draft.io_schema.output  # 缺失时兜底填充
    assert draft.memory_scope == "private"


def test_normalize_clips_name_length() -> None:
    parsed = AgentDraftDefinition(name="x" * 120, duty="d")
    draft = normalize_draft(parsed, "desc")
    assert len(draft.name) <= 50


# ---------------------------------------------------------------------------
# 生成主流程（mock LLM）
# ---------------------------------------------------------------------------
def test_generate_success_returns_structured_definition(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_ok(_sample_draft())])
    draft, fallback = _run(generate_agent_draft("帮我做一个财务分析助手", "zh"))
    assert fallback is False
    assert draft.name == "财务分析助手"
    assert draft.capabilities == ["financial_analysis", "report_writing"]
    assert draft.io_schema.input and draft.io_schema.output


def test_generate_uses_function_calling_structured_method(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, captured = _install_fake_llm(monkeypatch, [_ok(_sample_draft())])
    _run(generate_agent_draft("描述", "zh"))
    assert captured["structured_kwargs"].get("method") == "function_calling"
    assert captured["structured_kwargs"].get("include_raw") is True
    assert captured["schema"] is AgentDraftDefinition


def test_generate_retries_once_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_parse_fail(), _ok(_sample_draft())])
    draft, fallback = _run(generate_agent_draft("描述"))
    assert fallback is False
    assert draft.name == "财务分析助手"


def test_generate_falls_back_after_repeated_parse_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_llm(monkeypatch, [_parse_fail(), _parse_fail()])
    draft, fallback = _run(generate_agent_draft("代码审查助手"))
    assert fallback is True
    assert draft.io_schema.input and draft.io_schema.output  # 兜底仍含 Schema


def test_generate_falls_back_when_llm_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [RuntimeError("network down")])
    draft, fallback = _run(generate_agent_draft("帮我做一个助手"))
    assert fallback is True
    assert draft.io_schema.input and draft.io_schema.output


def test_generate_empty_description_returns_fallback_without_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queue, captured = _install_fake_llm(monkeypatch, [])
    _, fallback = _run(generate_agent_draft("   "))
    assert fallback is True
    assert captured == {}  # 未调用 LLM
    assert queue == []


def test_generate_normalizes_model_output_missing_io_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    partial = AgentDraftDefinition(name="助手", duty="处理日常任务")
    _install_fake_llm(monkeypatch, [_ok(partial)])
    draft, fallback = _run(generate_agent_draft("处理日常任务"))
    assert fallback is False
    assert draft.io_schema.input and draft.io_schema.output


# ---------------------------------------------------------------------------
# 依赖导入约定
# ---------------------------------------------------------------------------
def test_router_module_has_no_toplevel_langchain_import() -> None:
    """路由模块顶层不得出现 langchain* 导入（依赖必须函数内导入）。"""
    tree = ast.parse(inspect.getsource(draft_mod))
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert not name.split(".")[0].startswith("langchain"), f"顶层导入违规：{name}"


def test_prompt_module_is_pure_no_llm_import() -> None:
    """提示词模块是纯函数模块，不得导入 app.core.llm（发请求的编排在路由层）。"""
    tree = ast.parse(inspect.getsource(prompt_mod))
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            assert node.module != "app.core.llm"