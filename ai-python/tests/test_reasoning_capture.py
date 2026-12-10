"""思考链文本提取（纯函数）：只用模型真实输出，不做二次摘要/编造。"""

from __future__ import annotations

from types import SimpleNamespace

from app.core.orchestrator import _reasoning_summary, _reasoning_text_from_ai


def test_prefers_reasoning_content() -> None:
    ai = SimpleNamespace(
        additional_kwargs={"reasoning_content": "  先检查工作区，再写入文件  "},
        content="这条不应被使用",
    )
    assert _reasoning_text_from_ai(ai) == "先检查工作区，再写入文件"


def test_falls_back_to_content_intent() -> None:
    ai = SimpleNamespace(additional_kwargs={}, content="我准备读取配置文件并确认端口。")
    assert _reasoning_text_from_ai(ai) == "我准备读取配置文件并确认端口。"


def test_empty_when_model_emits_nothing() -> None:
    ai = SimpleNamespace(additional_kwargs={}, content="")
    assert _reasoning_text_from_ai(ai) == ""


def test_final_answer_turn_does_not_treat_content_as_reasoning() -> None:
    """最终回答轮：没有原生 reasoning_content 时不得把答案当思考重复展示。"""
    ai = SimpleNamespace(additional_kwargs={}, content="最终答案 OK")
    assert _reasoning_text_from_ai(ai, fallback_to_content=False) == ""


def test_final_answer_turn_keeps_native_reasoning() -> None:
    ai = SimpleNamespace(
        additional_kwargs={"reasoning_content": "先确认安全边界，再给出结论"},
        content="最终答案 OK",
    )
    assert (
        _reasoning_text_from_ai(ai, fallback_to_content=False)
        == "先确认安全边界，再给出结论"
    )


def test_summary_is_first_nonempty_line_and_limited() -> None:
    text = "\n# 标题\n第二行\n" + "长" * 100
    summary = _reasoning_summary(text, limit=20)
    assert summary.startswith("标题")
    assert len(summary) <= 21