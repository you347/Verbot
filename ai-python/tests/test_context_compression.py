"""W3.3 / W8.4 上下文压缩单测（默认关闭、稳定前缀、工具配对、事件无正文、fail-open）。

覆盖卡 §验收：

- 关闭时返回**同一 list 对象**、stats 为 None、不做任何字符统计（零遍历）；
- 未超 ``trigger_tokens`` 不压缩；超阈值压缩后 token / 字符数下降、条数可对账；
- 稳定前缀不变：system（含记忆召回段/硬规则）与用户消息（当前任务目标/约束）逐字不变；
- 最近 ``keep_recent`` 条原文保留；最近窗口边界向前扩展，工具调用配对不拆散；
- 已压缩行带 ``COMPRESSED_MARKER``，二次调用幂等（不再计数）；
- 事件 ``context_compacted`` payload 只有 before/after/条数/策略名，且不含正文惰性标记；
- 配置非法（负数/字符串/目标 ≥ 触发）回落安全默认；压缩异常 fail-open 并只 WARN。

不联网、不调真实 LLM/Java/WS；fake model 只回纯文本。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.context import compression
from app.context.compression import (
    COMPRESSED_MARKER,
    DEFAULT_KEEP_RECENT,
    DEFAULT_TARGET_TOKENS,
    DEFAULT_TRIGGER_TOKENS,
    MIN_TARGET_TOKENS,
    STRATEGY_NAME,
    CompressionConfig,
    CompressionStats,
    compress_messages,
    messages_total_chars,
)
from app.core import orchestrator as orch
from app.core.config import settings
from app.schemas.internal import AgentConfig

#: 正文惰性标记：压缩后不得出现在**事件 payload**里（只在上下文里被摘要掉）。
BODY_SENTINEL = "绝密正文片段-Z9Q-不可外泄"

#: 小水位：让用例在几十 KB 内触发压缩，避免测试慢。
SMALL = CompressionConfig(
    enabled=True, trigger_tokens=8_000, target_tokens=5_000, keep_recent=4
)


def _big(prefix: str, repeat: int) -> str:
    return prefix + "历史正文。" * repeat


def _conversation(turns: int = 8) -> tuple[list[Any], SystemMessage, list[str]]:
    """构造与 orchestrator 同构的上下文：system + (user, ai(tool_calls), tool) * N + 当前任务。"""
    system = SystemMessage(
        content="【系统指令】\n" + _big("【记忆召回】用户偏好：回答简洁。\n", 60)
    )
    messages: list[Any] = [system]
    call_ids: list[str] = []
    for index in range(turns):
        call_id = f"call_{index}"
        call_ids.append(call_id)
        messages.append(HumanMessage(content=f"第{index}轮用户输入：约束与目标。" * 20))
        messages.append(
            AIMessage(
                content=_big(f"第{index}轮说明：", 200),
                tool_calls=[{"name": "file_read", "args": {"path": f"f{index}.txt"}, "id": call_id}],
            )
        )
        messages.append(
            ToolMessage(
                content=_big(f"[工具 file_read 成功] 命中{index}：{BODY_SENTINEL}", 300),
                tool_call_id=call_id,
                name="file_read",
            )
        )
    messages.append(HumanMessage(content="当前任务：请汇总以上结果并输出结论。"))
    return messages, system, call_ids


def _tool_call_ids(messages: list[Any]) -> set[str]:
    """上下文里出现的全部工具调用 id（AIMessage.tool_calls ∪ ToolMessage.tool_call_id）。"""
    ids: set[str] = set()
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            if call.get("id"):
                ids.add(str(call["id"]))
        call_id = getattr(message, "tool_call_id", None)
        if call_id:
            ids.add(str(call_id))
    return ids


def _ai_call_ids(messages: list[Any]) -> set[str]:
    ids: set[str] = set()
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            if call.get("id"):
                ids.add(str(call["id"]))
    return ids


# ---------------------------------------------------------------------------
# 1) 默认关闭：零改动
# ---------------------------------------------------------------------------


def test_settings_defaults_off_and_conservative() -> None:
    fields = settings.__class__.model_fields
    assert fields["context_compression_enabled"].default is False
    assert fields["context_compression_trigger_tokens"].default == 30_000
    assert fields["context_compression_target_tokens"].default == 15_000
    assert fields["context_compression_trigger_chars"].default == 120_000
    assert fields["context_compression_target_chars"].default == 60_000
    assert fields["context_compression_keep_recent"].default == 8


def test_disabled_returns_same_object_and_does_zero_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """关闭时必须**原对象**返回，并跳过一切字符统计/边界计算。"""
    messages, _, _ = _conversation()

    def _boom(*_: Any, **__: Any) -> int:
        raise AssertionError("关闭时不得统计字符或计算窗口边界")

    monkeypatch.setattr(compression, "_text_size", _boom)
    monkeypatch.setattr(compression, "_recent_boundary", _boom)

    result = compress_messages(messages, CompressionConfig(enabled=False))

    assert result.messages is messages
    assert result.stats is None
    assert result.applied is False
    assert COMPRESSED_MARKER not in str(messages[2].content)


def test_orchestrator_disabled_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    """orchestrator 侧关闭时零导入/零改动（调用前 settings 短路）。"""
    messages, _, _ = _conversation()
    snapshot = [message.content for message in messages]
    monkeypatch.setattr(settings, "context_compression_enabled", False)

    asyncio.run(orch._maybe_compress_context(messages, state={"run_id": "r"}, task_id=1001))

    assert [message.content for message in messages] == snapshot


# ---------------------------------------------------------------------------
# 2) 未超阈值：不压缩
# ---------------------------------------------------------------------------


def test_below_trigger_is_noop() -> None:
    messages = [
        SystemMessage(content="【系统指令】稳定前缀"),
        HumanMessage(content="你好"),
        AIMessage(content="你好，我是助手。"),
    ]
    result = compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_tokens=10_000, target_tokens=5_000, keep_recent=2),
    )

    assert result.messages is messages
    assert result.stats is None


# ---------------------------------------------------------------------------
# 3) 超阈值：稳定前缀不变 + 最近 N 条保留 + 字符数下降
# ---------------------------------------------------------------------------


def test_compression_preserves_prefix_and_recent_window() -> None:
    messages, system, call_ids = _conversation()
    before_total = messages_total_chars(messages)
    human_snapshot = [
        (index, message.content)
        for index, message in enumerate(messages)
        if isinstance(message, HumanMessage)
    ]
    recent_snapshot = [message.content for message in messages[-SMALL.keep_recent :]]

    result = compress_messages(messages, SMALL)

    assert result.applied is True
    stats = result.stats
    assert stats is not None
    # 稳定前缀：system 对象与正文逐字不变（记忆召回段/硬规则都在里面）。
    assert messages[0] is system
    assert messages[0].content == system.content
    assert "【记忆召回】" in str(messages[0].content)
    # 用户消息（含当前任务目标/约束）一律不改写。
    for index, content in human_snapshot:
        assert messages[index].content == content, f"用户消息被改写：index={index}"
    # 最近 N 条原文保留。
    assert [message.content for message in messages[-SMALL.keep_recent :]] == recent_snapshot
    # 字符数下降，统计与实际一致。
    after_total = messages_total_chars(messages)
    assert after_total < before_total
    assert stats.before_chars == before_total
    assert stats.after_chars == after_total
    assert stats.dropped_messages > 0
    assert stats.strategy == STRATEGY_NAME
    # 工具调用配对未被拆散（id 集合完全一致，只换了 content）。
    assert _ai_call_ids(messages) == set(call_ids)
    assert _tool_call_ids(messages) == set(call_ids)
    # 被替换的行都带稳定前缀（可识别、可幂等跳过）。
    replaced = [
        message
        for message in messages
        if str(message.content).startswith(COMPRESSED_MARKER)
    ]
    assert len(replaced) == stats.dropped_messages
    # 压缩过的工具结果只剩摘要行：正文惰性标记已不在上下文里。
    assert all(BODY_SENTINEL not in str(message.content) for message in replaced)


def test_compression_is_idempotent() -> None:
    messages, _, _ = _conversation()
    first = compress_messages(messages, SMALL)
    assert first.stats is not None

    second = compress_messages(messages, SMALL)
    assert second.stats is None, "已压缩的上下文二次调用不得重复计数"
    assert second.messages is messages


def test_structured_content_is_left_untouched() -> None:
    """多模态/结构化 content 不参与压缩（避免破坏块结构）。"""
    content = [{"type": "text", "text": _big("图片说明：", 2_000)}]
    messages = [
        SystemMessage(content="【系统指令】稳定前缀"),
        AIMessage(content=content),
        HumanMessage(content="当前任务：解释这张图。"),
    ]
    result = compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_tokens=3_000, target_tokens=1_000, keep_recent=1),
    )
    assert result.stats is None
    # pydantic 会复制 list；用相等断言（块内容一字未改）。
    assert messages[1].content == content


# ---------------------------------------------------------------------------
# 4) 最近窗口边界：工具调用配对不拆散
# ---------------------------------------------------------------------------


def test_recent_boundary_expands_to_tool_owner() -> None:
    """keep_recent 恰好落在 ToolMessage 上时，其 owning AIMessage 一起留在原文窗口。"""
    tool_body = _big("[工具 file_read 成功] 命中：", 1_000)
    ai_body = _big("说明：", 1_000)
    messages = [
        SystemMessage(content="【系统指令】稳定前缀"),
        # 更早的一段历史（可压）
        AIMessage(content=_big("更早说明：", 1_000), tool_calls=[{"name": "file_read", "args": {}, "id": "old"}]),
        ToolMessage(content=_big("[工具 file_read 成功] 旧：", 1_000), tool_call_id="old", name="file_read"),
        # 最近一次工具调用：AI 在窗口外，Tool 在窗口内 → 边界必须扩展到 AI
        AIMessage(content=ai_body, tool_calls=[{"name": "file_read", "args": {}, "id": "tail"}]),
        ToolMessage(content=tool_body, tool_call_id="tail", name="file_read"),
    ]
    result = compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_tokens=6_000, target_tokens=3_000, keep_recent=1),
    )

    assert result.stats is not None
    # 最后一次工具调用两条都保持原文（配对完整）。
    assert messages[3].content == ai_body
    assert messages[4].content == tool_body
    # 更早那段被压成摘要，但 id 仍在（配对结构不变）。
    assert str(messages[1].content).startswith(COMPRESSED_MARKER)
    assert str(messages[2].content).startswith(COMPRESSED_MARKER)
    assert "old" in str(messages[1].content) or "old" in str(messages[2].content)
    assert _ai_call_ids(messages) == {"old", "tail"}
    assert _tool_call_ids(messages) == {"old", "tail"}


def test_dict_messages_are_supported() -> None:
    """普通 Mapping（非 LangChain 对象）同样可压，方便复用与测试。"""
    messages: list[Any] = [
        {"role": "system", "content": "【系统指令】稳定前缀"},
        {"role": "assistant", "content": _big("说明：", 1_000)},
        {"role": "tool", "name": "file_read", "tool_call_id": "c1", "content": _big("工具：", 1_000)},
        {"role": "user", "content": "当前任务：继续。"},
    ]
    result = compress_messages(
        messages,
        CompressionConfig(enabled=True, trigger_tokens=3_000, target_tokens=1_000, keep_recent=1),
    )
    assert result.stats is not None
    assert messages[0]["content"] == "【系统指令】稳定前缀"
    assert messages[2]["content"].startswith(COMPRESSED_MARKER)
    assert "tool_call_id=c1" in messages[2]["content"]
    assert messages[3]["content"] == "当前任务：继续。"


# ---------------------------------------------------------------------------
# 5) 配置钳制
# ---------------------------------------------------------------------------


def test_invalid_config_falls_back_to_safe_defaults() -> None:
    class _Bad:
        context_compression_enabled = True
        context_compression_trigger_tokens = -1
        context_compression_target_tokens = 10**9
        context_compression_keep_recent = -5

    cfg = CompressionConfig.from_settings(_Bad())

    assert cfg.enabled is True
    assert cfg.trigger_tokens == DEFAULT_TRIGGER_TOKENS
    assert cfg.target_tokens == DEFAULT_TARGET_TOKENS
    assert cfg.keep_recent == DEFAULT_KEEP_RECENT


def test_string_and_none_config_values_fall_back() -> None:
    class _Garbage:
        context_compression_enabled = False
        context_compression_trigger_tokens = "abc"
        context_compression_target_tokens = None
        context_compression_keep_recent = "x"

    cfg = CompressionConfig.from_settings(_Garbage())

    assert cfg.trigger_tokens == DEFAULT_TRIGGER_TOKENS
    assert cfg.target_tokens == DEFAULT_TARGET_TOKENS
    assert cfg.keep_recent == DEFAULT_KEEP_RECENT
    assert cfg.clamped() == cfg  # 钳制幂等


def test_legacy_char_settings_fall_back_to_token_watermarks() -> None:
    """旧 .env 的 trigger_chars/target_chars 仍可用：token 字段为默认时按 chars//4 换算。"""

    class _Legacy:
        context_compression_enabled = True
        context_compression_trigger_chars = 40_000
        context_compression_target_chars = 20_000
        context_compression_keep_recent = 4

    cfg = CompressionConfig.from_settings(_Legacy())
    assert cfg.trigger_tokens == 10_000
    assert cfg.target_tokens == 5_000


def test_target_above_trigger_is_clamped_below_it() -> None:
    cfg = CompressionConfig(
        enabled=True, trigger_tokens=10_000, target_tokens=20_000, keep_recent=8
    ).clamped()
    assert cfg.trigger_tokens == 10_000
    assert MIN_TARGET_TOKENS <= cfg.target_tokens < cfg.trigger_tokens


# ---------------------------------------------------------------------------
# 6) 事件 payload：只有 4 个短字段，无正文
# ---------------------------------------------------------------------------


def test_stats_payload_has_only_short_fields() -> None:
    payload = CompressionStats(
        before_chars=123_456, after_chars=45_678, dropped_messages=12
    ).to_event_payload()

    assert set(payload) == {"before_chars", "after_chars", "dropped_messages", "strategy"}
    assert payload["strategy"] == STRATEGY_NAME
    assert all(isinstance(payload[key], int) for key in ("before_chars", "after_chars", "dropped_messages"))


def test_orchestrator_emits_event_without_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    messages, _, _ = _conversation()
    captured: list[dict[str, Any]] = []

    async def _capture(event_type: str, **kwargs: Any) -> None:
        captured.append({"event_type": event_type, **kwargs})

    monkeypatch.setattr(orch, "_emit_semantic_event", _capture)
    monkeypatch.setattr(settings, "context_compression_enabled", True)
    monkeypatch.setattr(settings, "context_compression_trigger_tokens", SMALL.trigger_tokens)
    monkeypatch.setattr(settings, "context_compression_target_tokens", SMALL.target_tokens)
    monkeypatch.setattr(settings, "context_compression_keep_recent", SMALL.keep_recent)

    asyncio.run(
        orch._maybe_compress_context(
            messages, state={"run_id": "run-1"}, task_id=1001, step_order=3
        )
    )

    assert len(captured) == 1
    event = captured[0]
    assert event["event_type"] == "context_compacted"
    assert event["task_id"] == 1001
    assert event["run_id"] == "run-1"
    assert event["semantic_key"].startswith("compact:1001:run-1:3:")
    payload = event["payload"]
    assert set(payload) == {"before_chars", "after_chars", "dropped_messages", "strategy"}
    assert payload["before_chars"] > payload["after_chars"] > 0
    assert payload["dropped_messages"] > 0
    # 事件里绝不出现正文/提示词片段/工具参数。
    serialized = json.dumps(payload, ensure_ascii=False)
    assert BODY_SENTINEL not in serialized
    assert "历史正文" not in serialized
    assert "file_read" not in serialized
    assert len(serialized) < 200


def test_no_event_when_not_compressed(monkeypatch: pytest.MonkeyPatch) -> None:
    messages = [SystemMessage(content="【系统指令】"), HumanMessage(content="你好")]
    captured: list[str] = []

    async def _capture(event_type: str, **_: Any) -> None:
        captured.append(event_type)

    monkeypatch.setattr(orch, "_emit_semantic_event", _capture)
    monkeypatch.setattr(settings, "context_compression_enabled", True)

    asyncio.run(orch._maybe_compress_context(messages, state={"run_id": "r"}, task_id=1001))

    assert captured == []


# ---------------------------------------------------------------------------
# 7) fail-open：压缩异常只 WARN，不影响任务
# ---------------------------------------------------------------------------


def test_compression_exception_fails_open(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    messages, _, _ = _conversation()
    snapshot = [message.content for message in messages]

    def _boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(compression, "compress_messages", _boom)
    monkeypatch.setattr(settings, "context_compression_enabled", True)
    monkeypatch.setattr(settings, "context_compression_trigger_tokens", 1)

    with caplog.at_level("WARNING"):
        asyncio.run(orch._maybe_compress_context(messages, state={"run_id": "r"}, task_id=1001))

    assert [message.content for message in messages] == snapshot
    assert "上下文压缩失败" in caplog.text
    # 日志只带异常类型，不带正文。
    assert BODY_SENTINEL not in caplog.text


# ---------------------------------------------------------------------------
# 8) ReAct 循环接线：模型调用前压缩，关闭时逐字一致
# ---------------------------------------------------------------------------


class _CapturingModel:
    def __init__(self) -> None:
        self.seen: list[Any] = []

    def bind_tools(self, _schemas: Any) -> "_CapturingModel":
        return self

    async def ainvoke(self, messages: list[Any]) -> Any:
        self.seen = list(messages)
        return AIMessage(content="pong")


def _history(turns: int = 8) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for index in range(turns):
        items.append({"role": "user", "content": f"第{index}轮：请检查文件。约束：只读。"})
        items.append({"role": "assistant", "content": _big(f"第{index}轮结果：", 250)})
    items.append({"role": "user", "content": "当前任务：汇总输出。"})
    return items


def _run_with_compression(
    monkeypatch: pytest.MonkeyPatch, enabled: bool, history: list[dict[str, str]]
) -> list[Any]:
    from app.core import llm

    fake = _CapturingModel()
    monkeypatch.setattr(llm, "build_chat_model", lambda *_a, **_kw: fake)
    monkeypatch.setattr(settings, "context_compression_enabled", enabled)
    monkeypatch.setattr(settings, "context_compression_trigger_tokens", 5_000)
    monkeypatch.setattr(settings, "context_compression_target_tokens", 2_500)
    monkeypatch.setattr(settings, "context_compression_keep_recent", 4)

    async def _no_event(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(orch, "_emit_semantic_event", _no_event)

    out = asyncio.run(
        orch._call_llm_for_reply(
            AgentConfig(id=1, name="t", system_prompt="你是测试助手。"),
            history,
        )
    )
    assert out == "pong"
    return fake.seen


def test_react_loop_compacts_before_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history = _history()
    baseline = _run_with_compression(monkeypatch, False, history)
    compressed = _run_with_compression(monkeypatch, True, history)

    # 关闭时保持今天的组装：system 在前，历史逐条原文。
    assert isinstance(baseline[0], SystemMessage)
    assert str(baseline[0].content).startswith("【系统指令】")
    assert not any(
        str(message.content).startswith(COMPRESSED_MARKER) for message in baseline
    )

    # 开启后：条数不变、system 稳定前缀逐字不变、最近 N 条不变、总量下降。
    assert len(compressed) == len(baseline)
    assert str(compressed[0].content) == str(baseline[0].content)
    assert [message.content for message in compressed[-4:]] == [
        message.content for message in baseline[-4:]
    ]
    assert messages_total_chars(compressed) < messages_total_chars(baseline)
    assert any(str(message.content).startswith(COMPRESSED_MARKER) for message in compressed)