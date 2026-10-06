"""T3 意图识别单测。

约定
----
- **全程 mock LLM**：不向百炼发任何真实请求、不消耗额度。
  做法：monkeypatch ``app.core.llm.build_chat_model``，返回一个假模型，
  其 ``with_structured_output(...).ainvoke(...)`` 按预设队列返回
  ``include_raw`` 结构（dict）或抛异常。
- 覆盖 T3 卡「动作」第 8 条列出的全部用例。
"""

from __future__ import annotations

import ast
import asyncio
import inspect
from typing import Any

import pytest

from app.core import intent as intent_mod
from app.core.intent import (
    INTENT_LABELS,
    IntentResult,
    UpstreamError,
    classify,
)
from app.core.prompts.intent import INTENT_LABEL_DESCRIPTIONS
from app.schemas.internal import AgentConfig, SkillRef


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


def _install_fake_llm(monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]) -> tuple[list[Any], dict[str, Any]]:
    queue = list(outcomes)
    captured: dict[str, Any] = {}

    def fake_build(role: str = "chat", *, temperature: float = 0.7, **overrides: Any) -> _FakeModel:
        captured["role"] = role
        captured["temperature"] = temperature
        captured["overrides"] = overrides
        return _FakeModel(queue, captured)

    monkeypatch.setattr("app.core.llm.build_chat_model", fake_build)
    return queue, captured


def _ok(
    command_mode: str = "goal",
    intent_label: str = "file_query",
    confidence: float = 0.9,
    skills: tuple[str, ...] = (),
    reasoning: str = "",
) -> dict[str, Any]:
    return {
        "parsed": intent_mod._IntentLLMOutput(
            command_mode=command_mode,
            intent=intent_label,  # type: ignore[arg-type]
            confidence=confidence,
            suggested_skills=list(skills),
            reasoning=reasoning,
        ),
        "parsing_error": None,
        "raw": None,
    }


def _parse_fail() -> dict[str, Any]:
    return {"parsed": None, "parsing_error": ValueError("invalid json"), "raw": None}


def _agent(skill_codes: tuple[str, ...], **kwargs: Any) -> AgentConfig:
    return AgentConfig(
        id=1,
        name="测试 Agent",
        skills=[
            SkillRef(id=i + 1, skill_code=code, name=code)
            for i, code in enumerate(skill_codes)
        ],
        **kwargs,
    )


def _run(coro: Any) -> IntentResult:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 标签集 / 常量
# ---------------------------------------------------------------------------
def test_intent_labels_synced_with_prompt_descriptions() -> None:
    assert len(INTENT_LABELS) == len(set(INTENT_LABELS))
    assert set(INTENT_LABELS) == set(INTENT_LABEL_DESCRIPTIONS)


def test_no_toplevel_langchain_import() -> None:
    """模块顶层不得出现 langchain* 导入（依赖必须函数内导入）。"""
    tree = ast.parse(inspect.getsource(intent_mod))
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert not name.split(".")[0].startswith("langchain"), f"顶层导入违规：{name}"


# ---------------------------------------------------------------------------
# 基本分类
# ---------------------------------------------------------------------------
def test_file_query_goal(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_ok("goal", "file_query", 0.95, ("file_search",))])
    res = _run(classify("帮我看看桌面上有哪些PDF文件", agent_config=_agent(("file_search", "file_read", "file_write"))))
    assert res.intent == "file_query"
    assert "file_search" in res.suggested_skills
    assert res.command_mode == "goal"
    assert res.requires_plan_review is False


def test_chitchat_returns_no_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_ok("goal", "chitchat", 0.7, ())])
    res = _run(classify("你好呀，今天心情不错", agent_config=_agent(("file_search",))))
    assert res.intent == "chitchat"
    assert res.suggested_skills == []


def test_complex_task_uses_plan_and_requires_review(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(
        monkeypatch,
        [_ok("plan", "complex_task", 0.9, ("file_search", "file_write"), "多步任务")],
    )
    res = _run(classify(
        "先找出所有PDF，然后逐个总结，最后汇总成一份报告",
        agent_config=_agent(("file_search", "file_read", "file_write")),
    ))
    assert res.command_mode == "plan"
    assert res.requires_plan_review is True
    assert res.intent == "complex_task"


@pytest.mark.parametrize(
    ("mode", "expected_review"),
    [("goal", False), ("plan", True)],
)
def test_requires_plan_review_equals_mode(
    monkeypatch: pytest.MonkeyPatch, mode: str, expected_review: bool
) -> None:
    label = "complex_task" if mode == "plan" else "chitchat"
    _install_fake_llm(monkeypatch, [_ok(mode, label, 0.8, ())])
    res = _run(classify("随便说点什么", agent_config=_agent(("file_search",))))
    assert res.requires_plan_review is (res.command_mode == "plan")
    assert res.requires_plan_review is expected_review


# ---------------------------------------------------------------------------
# explicit_command_mode 优先
# ---------------------------------------------------------------------------
def test_explicit_mode_overrides_llm_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """LLM 判 goal，但 Java 显式指定 plan → 结果必须是 plan。"""
    _install_fake_llm(monkeypatch, [_ok("goal", "chitchat", 0.9, ())])
    res = _run(classify("随便问问", agent_config=_agent(("file_search",)), explicit_command_mode="plan"))
    assert res.command_mode == "plan"
    assert res.requires_plan_review is True


def test_explicit_mode_still_selects_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    """显式模式仍要计算技能（技能选择与命令模式是两件事）。"""
    _install_fake_llm(monkeypatch, [_ok("plan", "file_query", 0.9, ("file_search",))])
    res = _run(classify("列出文件", agent_config=_agent(("file_search",)), explicit_command_mode="goal"))
    assert res.command_mode == "goal"
    assert "file_search" in res.suggested_skills


# ---------------------------------------------------------------------------
# agent_config 缺省
# ---------------------------------------------------------------------------
def test_agent_config_none_falls_back_to_enabled_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_ok("goal", "file_query", 0.9, ("file_search",))])
    res = _run(classify("列出工作区文件"))  # agent_config=None
    assert res.intent == "file_query"
    assert "file_search" in res.suggested_skills


# ---------------------------------------------------------------------------
# 技能双重过滤
# ---------------------------------------------------------------------------
def test_hallucinated_and_out_of_candidate_skills_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(
        monkeypatch,
        [_ok("goal", "file_query", 0.9, ("file_search", "totally_fake_tool", "web_search"))],
    )
    res = _run(classify("找文件", agent_config=_agent(("file_search",))))
    assert res.suggested_skills == ["file_search"]
    assert "totally_fake_tool" not in res.suggested_skills
    assert "web_search" not in res.suggested_skills


def test_blocked_tools_filtered_even_without_agent_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """候选集来自 list_enabled()，P0/P1 禁用的 code_exec / shell_exec 必须被剔除。"""
    _install_fake_llm(monkeypatch, [_ok("goal", "file_write", 0.9, ("code_exec", "shell_exec"))])
    res = _run(classify("执行点代码"))  # agent_config=None → 候选取 list_enabled()
    assert res.suggested_skills == []
    assert "code_exec" not in res.suggested_skills
    assert "shell_exec" not in res.suggested_skills


# ---------------------------------------------------------------------------
# 解析失败：重试 1 次 → 降级
# ---------------------------------------------------------------------------
def test_parse_fail_retry_once_then_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(
        monkeypatch,
        [_parse_fail(), _ok("goal", "file_query", 0.9, ("file_search",))],
    )
    res = _run(classify("找文件", agent_config=_agent(("file_search",))))
    assert res.intent == "file_query"
    assert len(captured["invocations"]) == 2, "应重试 1 次"
    retry_messages = captured["invocations"][1]
    assert "重试提示" in retry_messages[0].content


def test_parse_fail_twice_degrades_without_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_parse_fail(), _parse_fail()])
    res = _run(classify("找文件", agent_config=_agent(("file_search",))))
    assert res.intent == "chitchat"
    assert res.confidence == 0.0
    assert res.command_mode == "goal"
    assert res.suggested_skills == []


def test_parse_fail_twice_degrades_honoring_explicit_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [_parse_fail(), _parse_fail()])
    res = _run(classify("找文件", agent_config=_agent(("file_search",)), explicit_command_mode="plan"))
    assert res.command_mode == "plan"
    assert res.requires_plan_review is True
    assert res.confidence == 0.0


def test_empty_input_degrades_without_llm_call(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(monkeypatch, [])
    res = _run(classify("   "))
    assert res.intent == "chitchat"
    assert res.confidence == 0.0
    assert "invocations" not in captured, "空输入不应调用 LLM"


# ---------------------------------------------------------------------------
# 上游失败
# ---------------------------------------------------------------------------
def test_upstream_failure_raises_upstream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_llm(monkeypatch, [ConnectionError("network down")])
    with pytest.raises(UpstreamError) as exc_info:
        _run(classify("找文件", agent_config=_agent(("file_search",))))
    assert exc_info.value.code == 50001
    assert exc_info.value.http_status == 502


# ---------------------------------------------------------------------------
# 调用约定：档位 / 温度 / 结构化方式
# ---------------------------------------------------------------------------
def test_low_temperature_and_function_calling(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(monkeypatch, [_ok("goal", "chitchat", 0.8, ())])
    _run(classify("你好", agent_config=_agent(("file_search",))))
    assert captured["temperature"] <= 0.3
    assert captured["structured_kwargs"]["method"] == "function_calling"
    assert captured["structured_kwargs"]["include_raw"] is True
    assert "enable_thinking" not in captured["overrides"], "不得在意图层重复传 enable_thinking"


def test_simple_input_uses_chat_role(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(monkeypatch, [_ok("goal", "file_query", 0.9, ())])
    _run(classify("列一下文件", agent_config=_agent(("file_search",))))
    assert captured["role"] == "chat"


def test_multi_step_input_upgrades_to_reasoning_role(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(monkeypatch, [_ok("plan", "complex_task", 0.9, ())])
    _run(classify(
        "先找出所有PDF，然后逐个总结，最后汇总成一份报告",
        agent_config=_agent(("file_search",)),
    ))
    assert captured["role"] == "reasoning"


def test_explicit_plan_upgrades_to_reasoning_role(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(monkeypatch, [_ok("goal", "chitchat", 0.9, ())])
    _run(classify("随便说说", agent_config=_agent(("file_search",)), explicit_command_mode="plan"))
    assert captured["role"] == "reasoning"


# ---------------------------------------------------------------------------
# Prompt 不含敏感配置
# ---------------------------------------------------------------------------
def test_prompt_excludes_sensitive_config(monkeypatch: pytest.MonkeyPatch) -> None:
    _queue, captured = _install_fake_llm(monkeypatch, [_ok("goal", "chitchat", 0.8, ())])
    agent = _agent(
        ("file_search",),
        system_prompt="你是文件助理",
        api_key_id=12345,
        api_key_alias="my-secret-alias",
        workspace_path="C:/very/secret/path",
    )
    _run(classify("你好", agent_config=agent))
    system_text = captured["invocations"][0][0].content
    assert "你是文件助理" in system_text
    for leaked in ("12345", "my-secret-alias", "C:/very/secret/path"):
        assert leaked not in system_text