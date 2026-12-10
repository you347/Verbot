"""多模型切换单测（2026-12-10）。

覆盖：
1. ``build_chat_model`` 的 Agent 级覆盖优先级（模型名 / base_url / api_key / thinking）；
2. chat 档始终关闭 thinking，reasoning 档按入参或全局回落；
3. Agent 显式选择模型时不被本地 llama.cpp 兜底吞掉；
4. ``orchestrator._agent_llm_override`` 的取值与 vision 能力门槛。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from pydantic import SecretStr

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import llm  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.orchestrator import _agent_llm_override  # noqa: E402
from app.schemas.internal import AgentConfig  # noqa: E402


class _FakeChatOpenAI:
    """捕获构造参数的 ChatOpenAI 替身（不发网络请求）。"""

    captured: dict = {}

    def __init__(self, **kwargs):
        type(self).captured = dict(kwargs)


@pytest.fixture(autouse=True)
def _llm_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "local_llm_enabled", False)
    monkeypatch.setattr(settings, "dashscope_api_key", SecretStr("sk-global"))
    monkeypatch.setattr(settings, "bailian_model", "global-chat")
    monkeypatch.setattr(settings, "bailian_model_reasoning", "global-reasoning")
    monkeypatch.setattr(settings, "bailian_model_vision", "global-vision")
    monkeypatch.setattr(settings, "bailian_enable_thinking", False)
    monkeypatch.setattr(settings, "dashscope_base_url", "https://global.example/v1")
    monkeypatch.setattr(llm, "ChatOpenAI", _FakeChatOpenAI)


def _agent_config(**kwargs) -> AgentConfig:
    payload = {"id": 1, "name": "demo-agent", **kwargs}
    return AgentConfig.model_validate(payload)


def test_chat_agent_override_wins_and_thinking_opt_in() -> None:
    llm.build_chat_model(
        "chat",
        temperature=0.3,
        model_name="agent-model",
        base_url="https://agent.example/v1",
        api_key="sk-agent",
        enable_thinking=True,
    )
    captured = _FakeChatOpenAI.captured
    assert captured["model"] == "agent-model"
    assert captured["base_url"] == "https://agent.example/v1"
    assert captured["api_key"] == "sk-agent"
    assert captured["temperature"] == 0.3
    # Agent 模型显式开启「透传思考模式」后，chat 档也允许 reasoning_content，
    # 供思考链展示；未开启时仍硬关闭（见下一个用例）。
    assert captured["model_kwargs"]["extra_body"]["enable_thinking"] is True


def test_chat_thinking_stays_off_without_agent_opt_in() -> None:
    llm.build_chat_model("chat", model_name="agent-model", api_key="sk-agent")
    assert _FakeChatOpenAI.captured["model_kwargs"]["extra_body"]["enable_thinking"] is False


def test_reasoning_thinking_uses_agent_flag_then_global_fallback() -> None:
    llm.build_chat_model("reasoning", model_name="r1", api_key="sk-r", enable_thinking=True)
    assert _FakeChatOpenAI.captured["model_kwargs"]["extra_body"]["enable_thinking"] is True

    llm.build_chat_model("reasoning", model_name="r1", api_key="sk-r")
    assert _FakeChatOpenAI.captured["model_kwargs"]["extra_body"]["enable_thinking"] is False

    settings.bailian_enable_thinking = True  # type: ignore[misc]
    try:
        llm.build_chat_model("reasoning", model_name="r1", api_key="sk-r")
        assert _FakeChatOpenAI.captured["model_kwargs"]["extra_body"]["enable_thinking"] is True
    finally:
        settings.bailian_enable_thinking = False  # type: ignore[misc]


def test_defaults_still_use_global_settings() -> None:
    llm.build_chat_model("chat")
    captured = _FakeChatOpenAI.captured
    assert captured["model"] == "global-chat"
    assert captured["base_url"] == "https://global.example/v1"
    assert captured["api_key"] == "sk-global"


def test_agent_model_bypasses_local_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "local_llm_enabled", True)
    llm.build_chat_model("chat", model_name="agent-model", api_key="sk-agent")
    assert _FakeChatOpenAI.captured["model"] == "agent-model"

    llm.build_chat_model("chat")
    assert _FakeChatOpenAI.captured["model"] == settings.local_llm_model


def test_agent_llm_override_extracts_secret_and_skips_vision_without_capability() -> None:
    config = _agent_config(
        model_name="agent-model",
        model_base_url="https://agent.example/v1",
        enable_thinking=True,
        supports_vision=False,
        api_key=SecretStr("sk-agent"),
    )

    chat = _agent_llm_override(config, "chat")
    assert chat == {
        "model_name": "agent-model",
        "base_url": "https://agent.example/v1",
        "api_key": "sk-agent",
        "enable_thinking": True,
    }

    reasoning = _agent_llm_override(config, "reasoning")
    assert reasoning["enable_thinking"] is True

    # vision：模型未声明支持图像 → 整体回落全局（不覆盖任何参数）
    assert _agent_llm_override(config, "vision") == {}

    supported = _agent_config(model_name="vision-model", supports_vision=True, api_key=SecretStr("sk-v"))
    vision = _agent_llm_override(supported, "vision")
    assert vision["model_name"] == "vision-model"
    assert vision["api_key"] == "sk-v"
    assert "enable_thinking" not in vision


def test_agent_llm_override_empty_for_legacy_agent() -> None:
    config = _agent_config()
    assert _agent_llm_override(config, "chat") == {}
    assert _agent_llm_override(config, "reasoning") == {}


def test_agent_llm_override_tolerates_plain_string_key() -> None:
    config = _agent_config(model_name="m", api_key="plain-key")
    assert _agent_llm_override(config, "chat")["api_key"] == "plain-key"


def test_chatopenai_extracts_native_reasoning_content() -> None:
    """langchain-openai 会丢弃 reasoning_content；兼容子类必须补回，供思考链展示。"""
    model = llm._REASONING_CHAT_MODEL_CLASS(model="m", api_key="sk-x")
    result = model._create_chat_result(  # noqa: SLF001 - 单测直接覆盖解析层
        {
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "OK",
                        "reasoning_content": "  先确认安全边界，再给出结论  ",
                    },
                    "finish_reason": "stop",
                }
            ],
        }
    )
    ai = result.generations[0].message
    assert ai.content == "OK"
    assert ai.additional_kwargs["reasoning_content"] == "先确认安全边界，再给出结论"
