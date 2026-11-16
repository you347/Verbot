"""本文件用途：PET-14「闲聊情绪标签」的验收单测（Wave 4 Lane A，卡 §1 白名单由主控追加）。

覆盖卡 §4 的三条判据：
  - V-2：``classify_emotion`` 6 档各 2 条样本 + 未匹配回落 ``neutral`` + 取值域恒定
  - V-3：只有闲聊（intent == chitchat）的 assistant 回复带 ``emotion``；
         complex_task **不带** emotion 字段（``metadata`` 直接为 ``None``，不是 neutral）
  - V-7（后端侧）：非法 / 未知标签回落 ``neutral``，分类器抛错不阻塞回复链路

运行方式：
    cd ai-python && py -3.14 -m pytest -q tests/test_emotion.py

纪律：本文件不联网、不调 LLM——``build_chat_model`` 与 WS 连接管理器一律用替身。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import orchestrator as orch  # noqa: E402
from app.core.emotion import (  # noqa: E402
    DEFAULT_EMOTION,
    EMOTION_LABELS,
    classify_emotion,
    normalize_emotion,
)
from app.schemas.internal import AgentConfig  # noqa: E402


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# V-2 · 6 档各 2 条样本（判据来源：PET-14 卡 动作 1 冻结表）
# ---------------------------------------------------------------------------

SAMPLES: list[tuple[str, str]] = [
    # happy —— 致谢 / 夸奖 / 好消息 / 正面语气词
    ("happy", "不客气，能帮上你我也很开心。"),
    ("happy", "这次的结果我很满意，辛苦啦。"),
    # excited —— 感叹号密集 / 惊喜词 / 叠词
    ("excited", "哇，一次就跑通了，太棒了！！！"),
    ("excited", "天哪，居然是第一名，哈哈哈哈"),
    # sad —— 失落 / 抱歉 / 告别
    ("sad", "唉，这次没帮上你，心里有点失落。"),
    ("sad", "对不起，让你白等这么久，我先走了。"),
    # worried —— 疑问 + 负面词 / 出错 / 求助
    ("worried", "这里又报错了，怎么办？"),
    ("worried", "我有点担心这个方案会失败。"),
    # shy —— 被夸 / 客套 / 含糊语气
    ("shy", "哎呀，被你这么一说我都不好意思了。"),
    ("shy", "唔……过奖了，我还有点害羞。"),
    # neutral —— 未匹配回落（含纯事实陈述与空串）
    ("neutral", "工作区里共有 3 个 Markdown 文件。"),
    ("neutral", ""),
]


@pytest.mark.parametrize("expected,text", SAMPLES, ids=[f"{e}-{i}" for i, (e, _) in enumerate(SAMPLES)])
def test_classify_emotion_six_labels(expected: str, text: str) -> None:
    assert classify_emotion(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "今天的天气是多云，气温 12 到 18 度。",
        "我已经把文件移动到 output 目录了。",
        "   ",
        "42",
    ],
)
def test_unmatched_falls_back_to_neutral(text: str) -> None:
    """未匹配 / 纯空白一律 neutral——不许猜。"""
    assert classify_emotion(text) == DEFAULT_EMOTION


@pytest.mark.parametrize("text", SAMPLES + [("neutral", "随便一句普通的话")])
def test_label_domain_is_closed(text: tuple[str, str]) -> None:
    """取值域封闭：任何输入只能得到 6 个标签之一。"""
    assert classify_emotion(text[1]) in EMOTION_LABELS


def test_classify_emotion_is_pure_and_io_free() -> None:
    """同一输入重复判定结果一致（纯规则、无状态、无随机）。"""
    text = "谢谢你，帮了大忙！"
    assert {classify_emotion(text) for _ in range(20)} == {"happy"}


def test_non_string_input_returns_neutral() -> None:
    """防御：非字符串（上游万一传 None / dict）回落 neutral，不抛异常。"""
    assert classify_emotion(None) == "neutral"  # type: ignore[arg-type]
    assert classify_emotion({"a": 1}) == "neutral"  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# V-7（后端侧）· 非法 emotion 取值回落
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    ["joy", "NEUTRAL", "", "angst", None, 3, {"emotion": "happy"}],
)
def test_normalize_emotion_rejects_out_of_domain(raw: Any) -> None:
    assert normalize_emotion(raw) == "neutral"


@pytest.mark.parametrize("label", EMOTION_LABELS)
def test_normalize_emotion_passes_valid_labels(label: str) -> None:
    assert normalize_emotion(label) == label


# ---------------------------------------------------------------------------
# V-3 · 只有闲聊回复带 emotion（走真实 execute_node → conversation_message）
# ---------------------------------------------------------------------------


class _FakeConnectionManager:
    def __init__(self) -> None:
        self.sent: list[tuple[int, Any]] = []

    async def send_to_user(self, user_id: int, event: Any) -> int:
        self.sent.append((user_id, event))
        return 0


class _FakeChatModel:
    """假 ChatModel：不联网，固定回一句闲聊答复。"""

    def __init__(self, reply: str) -> None:
        self._reply = reply

    def bind_tools(self, schemas: list[dict[str, Any]]):  # noqa: ARG002
        return self

    async def ainvoke(self, messages: list[Any]):  # noqa: ARG002
        from langchain_core.messages import AIMessage

        return AIMessage(content=self._reply)


class _FakeJavaClient:
    async def report_task_status(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}

    async def report_task_step(self, task_id: int, **kwargs: Any) -> dict[str, Any]:
        return {}


def _agent_config() -> AgentConfig:
    """无技能的 Agent：ReAct 循环第一轮就出文本，测试不需要 registry。"""
    return AgentConfig(
        id=1,
        name="测试Agent",
        system_prompt="你是一个助手。",
        max_turns=2,
        temperature=0.2,
        skills=[],
    )


def _state(intent: str) -> dict[str, Any]:
    return {
        "task_id": 4242,
        "agent_id": 1,
        "user_id": 7,
        "session_id": "sess-pet14",
        "command_mode": "goal",
        "agent_config": _agent_config(),
        "input_text": "在吗",
        "workspace_path": "ws",
        "intent_result": {"intent": intent, "command_mode": "goal", "confidence": 0.9},
        "conversation_history": [],
        "final_output": "",
    }


def _assistant_metadata(manager: _FakeConnectionManager) -> Optional[dict[str, Any]]:
    """从真实发出的 WS 事件里取 assistant ``conversation_message`` 的 metadata 原文。"""
    for _user_id, event in manager.sent:
        if event.get("type") != "conversation_message":
            continue
        data = event.get("data") or {}
        if data.get("role") == "assistant":
            return data.get("metadata")
    raise AssertionError("execute_node 没有发出 assistant conversation_message")


def _run_execute(monkeypatch: pytest.MonkeyPatch, *, intent: str, reply: str) -> _FakeConnectionManager:
    manager = _FakeConnectionManager()
    monkeypatch.setattr("app.routers.ws.get_connection_manager", lambda: manager)
    monkeypatch.setattr(
        "app.core.llm.build_chat_model", lambda role="chat", **kw: _FakeChatModel(reply)
    )
    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _FakeJavaClient()
    )
    run(orch.execute_node(_state(intent)))
    return manager


def test_chitchat_reply_carries_emotion_metadata(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    manager = _run_execute(
        monkeypatch, intent="chitchat", reply="不客气，能帮上你我也很开心。"
    )
    metadata = _assistant_metadata(manager)
    # V-3 证据：原文打印（贴进报告用）
    print("CHITCHAT metadata:", json.dumps(metadata, ensure_ascii=False))
    assert metadata == {
        "mode": "chitchat",
        "emotion": "happy",
        "emotion_source": "rule",
    }


def test_complex_task_reply_carries_no_emotion_field(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    manager = _run_execute(
        monkeypatch,
        intent="complex_task",
        reply="已完成三份报告的整理，正在汇总数据。",
    )
    metadata = _assistant_metadata(manager)
    print("COMPLEX_TASK metadata:", json.dumps(metadata, ensure_ascii=False))
    # 非闲聊**不带** emotion 字段（不是带 neutral）
    assert not metadata
    assert "emotion" not in (metadata or {})


def test_user_message_never_carries_emotion(monkeypatch: pytest.MonkeyPatch) -> None:
    """user 侧 conversation_message 不受本卡影响：metadata 恒为 None。"""
    manager = _run_execute(monkeypatch, intent="chitchat", reply="好耶，搞定！")
    events = [
        e for _u, e in manager.sent if e.get("type") == "conversation_message"
    ]
    users = [e for e in events if (e.get("data") or {}).get("role") == "user"]
    assert users and all((e.get("data") or {}).get("metadata") in (None, {}) for e in users)


def test_missing_intent_result_is_not_chitchat(monkeypatch: pytest.MonkeyPatch) -> None:
    """状态里没有 intent_result（骨架降级 / 直接调节点）→ 不带 emotion。"""
    state = _state("chitchat")
    state.pop("intent_result")
    metadata = orch._chitchat_metadata(state, "谢谢你呀")  # noqa: SLF001 - 单测就是要验内部函数
    assert metadata is None


def test_classifier_failure_does_not_break_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    """分类器万一抛错 → 放弃 emotion，回复照常发出。"""

    def boom(_text: str) -> str:
        raise RuntimeError("boom")

    monkeypatch.setattr("app.core.emotion.classify_emotion", boom)
    metadata = orch._chitchat_metadata(_state("chitchat"), "随便一句")  # noqa: SLF001
    assert metadata is None
