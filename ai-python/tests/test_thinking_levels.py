"""思考档位与有效上下文窗口（2026-12-11 P5）。

覆盖：
1. ``_build_extra_body`` 按模型思考形态映射厂商参数（enable_thinking / thinking_budget / reasoning_effort）；
2. ``_agent_llm_override`` 的档位优先级（Agent 覆盖 > 模型档位中间值，非法档位回退中间值）；
3. ``_effective_context_tokens`` 的「Agent 覆盖 > 模型窗口，并钳制到模型窗口」口径。
"""

from __future__ import annotations

import pytest

from app.core.llm import _build_extra_body
from app.core.orchestrator import _agent_llm_override, _effective_context_tokens
from app.schemas.internal import AgentConfig


def _agent(**kwargs) -> AgentConfig:
    base = {"id": 1, "name": "t", "model_name": "qwen3.8-flash"}
    base.update(kwargs)
    return AgentConfig(**base)


# ---------------------------------------------------------------------------
# 1. extra_body 映射
# ---------------------------------------------------------------------------


def test_enable_thinking_off_disables() -> None:
    body = _build_extra_body("chat", thinking_mode="enable_thinking", thinking_level="off")
    assert body == {"enable_thinking": False}


def test_thinking_budget_maps_level_to_ratio() -> None:
    body = _build_extra_body(
        "chat",
        thinking_mode="thinking_budget",
        thinking_level="high",
        thinking_budget_max=32_000,
    )
    assert body["enable_thinking"] is True
    assert body["thinking_budget"] == 19_200


def test_thinking_budget_defaults_without_max() -> None:
    body = _build_extra_body(
        "chat", thinking_mode="thinking_budget", thinking_level="xhigh"
    )
    assert body == {"enable_thinking": True, "thinking_budget": 32_768}


def test_reasoning_effort_maps_and_degrades_xhigh() -> None:
    assert _build_extra_body(
        "chat", thinking_mode="reasoning_effort", thinking_level="medium"
    ) == {"reasoning_effort": "medium"}
    assert _build_extra_body(
        "chat", thinking_mode="reasoning_effort", thinking_level="xhigh"
    ) == {"reasoning_effort": "high"}


def test_reasoning_effort_off_sends_nothing() -> None:
    assert _build_extra_body(
        "chat", thinking_mode="reasoning_effort", thinking_level="off"
    ) == {}


def test_none_mode_disables_thinking() -> None:
    assert _build_extra_body(
        "chat", enable_thinking=True, thinking_mode="none", thinking_level="high"
    ) == {"enable_thinking": False}


def test_legacy_boolean_still_works() -> None:
    assert _build_extra_body("chat", True) == {"enable_thinking": True}
    assert _build_extra_body("chat", False) == {"enable_thinking": False}


def test_vision_always_disables_thinking() -> None:
    assert _build_extra_body(
        "vision", thinking_mode="thinking_budget", thinking_level="xhigh"
    ) == {"enable_thinking": False}


# ---------------------------------------------------------------------------
# 2. Agent 覆盖解析
# ---------------------------------------------------------------------------


def test_agent_level_override_wins_and_passes_budget() -> None:
    agent = _agent(
        model_thinking_mode="thinking_budget",
        model_thinking_levels="low,medium,high,xhigh",
        thinking_level="xhigh",
        model_thinking_budget_max=16_384,
    )
    overrides = _agent_llm_override(agent, "chat")
    assert overrides["thinking_mode"] == "thinking_budget"
    assert overrides["thinking_level"] == "xhigh"
    assert overrides["thinking_budget_max"] == 16_384
    assert overrides["enable_thinking"] is True


def test_invalid_agent_level_falls_back_to_middle() -> None:
    agent = _agent(
        model_thinking_mode="reasoning_effort",
        model_thinking_levels="low,medium,high",
        thinking_level="xhigh",
    )
    overrides = _agent_llm_override(agent, "chat")
    assert overrides["thinking_level"] == "medium"
    assert overrides["thinking_mode"] == "reasoning_effort"


def test_legacy_agent_without_thinking_mode_keeps_boolean() -> None:
    agent = _agent(enable_thinking=True)
    assert _agent_llm_override(agent, "chat")["enable_thinking"] is True


# ---------------------------------------------------------------------------
# 3. 有效上下文窗口
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("agent_max", "model_window", "expected"),
    [
        (None, 1_000_000, 1_000_000),
        (64_000, 1_000_000, 64_000),
        (2_000_000, 1_000_000, 1_000_000),
        (None, None, 0),
        (0, 0, 0),
    ],
)
def test_effective_context_tokens(agent_max, model_window, expected) -> None:
    agent = _agent(max_context_tokens=agent_max, model_context_window=model_window)
    assert _effective_context_tokens(agent) == expected


def test_effective_context_tokens_without_agent() -> None:
    assert _effective_context_tokens(None) == 0
