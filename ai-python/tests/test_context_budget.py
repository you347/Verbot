"""Agent 级上下文预算（app.context.budget）单元测试。

覆盖：token 估算、触发/目标、system/最近 user 保护、工具配对、整组删除、
幂等、fail-open 与事件 payload（不含正文）。
"""

from __future__ import annotations

from app.context.budget import (
    BUDGET_MARKER,
    BUDGET_STRATEGY,
    BudgetConfig,
    enforce_budget,
    estimate_messages_tokens,
    estimate_text_tokens,
)


def _system(text: str = "system rules") -> dict:
    return {"type": "system", "content": text}


def _user(text: str) -> dict:
    return {"type": "human", "content": text}


def _assistant(text: str, tool_calls: list[dict] | None = None) -> dict:
    message = {"type": "ai", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message


def _tool(text: str, call_id: str = "c1") -> dict:
    return {"type": "tool", "tool_call_id": call_id, "name": "read_file", "content": text}


def test_estimate_text_tokens_cjk_and_ascii() -> None:
    from app.context.tokenizer import tokenizer_backend

    assert tokenizer_backend() == "qwen-tiktoken"
    assert estimate_text_tokens("你好世界") == 2
    assert estimate_text_tokens("abcd") == 1
    assert estimate_text_tokens("abcde") == 2
    assert estimate_text_tokens("你好，世界 hello world") == 5
    assert estimate_text_tokens("") == 0
    # 真实 tokenizer 对中文不再按 chars/4 低估
    sample = "历史正文。" * 200
    assert estimate_text_tokens(sample) > len(sample) // 4


def test_estimate_messages_tokens_adds_overhead() -> None:
    messages = [_user("abcd"), _assistant("你好")]
    assert estimate_messages_tokens(messages) == (
        estimate_text_tokens("abcd") + 4
    ) + (estimate_text_tokens("你好") + 4)


def test_estimate_messages_tokens_includes_tool_call_arguments() -> None:
    args = "x" * 4000
    message = _assistant(
        "",
        [
            {
                "id": "call_1",
                "function": {"name": "write_file", "arguments": args},
            }
        ],
    )
    plain = _assistant("")
    assert estimate_messages_tokens([message]) > estimate_messages_tokens([plain]) + 400


def test_estimate_messages_tokens_counts_tool_results_and_system() -> None:
    messages = [
        _system("S" * 2000),
        _tool("R" * 8000, "c1"),
    ]
    assert estimate_messages_tokens(messages) >= 900 + 3900


def test_noop_below_trigger() -> None:
    messages = [_system(), _user("small"), _assistant("small reply")]
    config = BudgetConfig(max_tokens=100_000, keep_recent=2)
    result = enforce_budget(messages, config)
    assert result.messages is messages
    assert result.stats is None


def test_compresses_old_assistant_and_tool_without_touching_protected() -> None:
    system = _system("SYSTEM-MUST-STAY")
    last_user = _user("CURRENT-USER-MUST-STAY")
    old_assistant = _assistant("旧回复" * 700)
    old_tool = _tool("工具结果" * 700)
    messages = [system, old_assistant, old_tool, last_user]

    config = BudgetConfig(max_tokens=4_000, keep_recent=1, trigger_ratio=0.2, target_ratio=0.1)
    before_system = system["content"]
    before_user = last_user["content"]
    result = enforce_budget(messages, config)

    assert result.stats is not None
    assert result.stats.strategy == BUDGET_STRATEGY
    assert result.stats.summarized_messages >= 2
    assert result.messages[0]["content"] == before_system
    assert result.messages[-1]["content"] == before_user
    assert result.messages[1]["content"].startswith(BUDGET_MARKER)
    assert result.messages[1].get("tool_calls") is None
    assert result.messages[2]["content"].startswith(BUDGET_MARKER)
    assert result.messages[2]["tool_call_id"] == "c1"
    assert result.stats.after_tokens <= config.target_tokens


def test_tool_pairing_preserved_when_compressed() -> None:
    system = _system()
    assistant = _assistant("调用工具", [{"id": "c9"}])
    tool = _tool("结果" * 3000, "c9")
    last_user = _user("继续")
    messages = [system, assistant, tool, last_user]

    config = BudgetConfig(max_tokens=4_000, keep_recent=1, trigger_ratio=0.2, target_ratio=0.1)
    result = enforce_budget(messages, config)

    assert result.stats is not None
    assert result.messages[1]["tool_calls"] == [{"id": "c9"}]
    assert result.messages[2]["tool_call_id"] == "c9"


def test_drops_oldest_complete_groups_when_target_requires() -> None:
    messages: list[dict] = [_system()]
    for index in range(20):
        messages.append(_assistant(f"旧回复 {index} " + "字" * 80, [{"id": f"c{index}"}]))
        messages.append(_tool("工具结果 " + "字" * 80, f"c{index}"))
    messages.append(_user("当前问题"))

    config = BudgetConfig(max_tokens=4_000, keep_recent=2, trigger_ratio=0.2, target_ratio=0.1)
    result = enforce_budget(messages, config)

    assert result.stats is not None
    assert result.stats.dropped_messages > 0
    assert result.stats.after_tokens <= config.target_tokens
    # system 与最后 user 仍在
    assert result.messages[0]["type"] == "system"
    assert result.messages[-1]["content"] == "当前问题"
    # 不留下孤立的 tool（每个 tool 仍能找到 owning assistant 的 tool_call）
    owned: set[str] = set()
    for message in result.messages:
        if message.get("type") == "ai":
            for call in message.get("tool_calls") or []:
                owned.add(str(call.get("id")))
        if message.get("type") == "tool":
            assert message.get("tool_call_id") in owned


def test_idempotent_second_run_is_noop() -> None:
    messages = [_system(), _assistant("x" * 8000), _tool("y" * 8000), _user("当前")]
    config = BudgetConfig(max_tokens=4_000, keep_recent=1, trigger_ratio=0.2, target_ratio=0.1)
    first = enforce_budget(messages, config)
    assert first.stats is not None
    second = enforce_budget(first.messages, config)
    assert second.stats is None


def test_fail_open_when_only_protected_messages_remain() -> None:
    messages = [_system("S" * 5000), _user("U" * 5000)]
    config = BudgetConfig(max_tokens=4_000, keep_recent=0, trigger_ratio=0.2, target_ratio=0.1)
    result = enforce_budget(messages, config)
    assert result.messages is messages
    assert result.stats is None


def test_event_payload_has_no_body() -> None:
    messages = [_system(), _assistant("正文哨兵" * 1000), _user("当前")]
    config = BudgetConfig(max_tokens=4_000, keep_recent=1, trigger_ratio=0.2, target_ratio=0.1)
    result = enforce_budget(messages, config)
    payload = result.stats.to_event_payload() if result.stats else {}
    assert set(payload) == {
        "before_tokens",
        "after_tokens",
        "max_context_tokens",
        "summarized_messages",
        "dropped_messages",
        "strategy",
    }
    assert "正文哨兵" not in str(payload)
