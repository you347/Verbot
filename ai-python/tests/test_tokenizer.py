"""真实 tokenizer 计量单测（Qwen BPE，替代 chars/4 近似）。"""

from __future__ import annotations

from app.context.tokenizer import (
    TOKENIZER_BACKEND_QWEN,
    count_messages_tokens,
    count_text_tokens,
    get_token_counter,
    is_real_tokenizer,
    tokenizer_backend,
)


def test_qwen_tokenizer_backend_is_real() -> None:
    assert tokenizer_backend() == TOKENIZER_BACKEND_QWEN
    assert is_real_tokenizer() is True
    assert get_token_counter().backend == TOKENIZER_BACKEND_QWEN


def test_qwen_counts_cjk_and_ascii() -> None:
    assert count_text_tokens("") == 0
    assert count_text_tokens(None) == 0
    assert count_text_tokens("abcd") == 1
    assert count_text_tokens("abcde") == 2
    assert count_text_tokens("你好世界") == 2
    assert count_text_tokens("你好，世界 hello world") == 5
    # 中文不再被 chars/4 低估：1000 字中文约 600 token，远高于 250
    sample = "历史正文。" * 200
    assert count_text_tokens(sample) == 600
    assert count_text_tokens(sample) > len(sample) // 4


def test_count_messages_includes_overhead_and_tool_args() -> None:
    plain = {"type": "ai", "content": "ok"}
    with_args = {
        "type": "ai",
        "content": "ok",
        "tool_calls": [
            {"id": "call_1", "function": {"name": "file_read", "arguments": "x" * 4000}}
        ],
    }
    assert count_messages_tokens([plain]) == count_text_tokens("ok") + 4
    assert count_messages_tokens([with_args]) > count_messages_tokens([plain]) + 400


def test_multimodal_content_blocks_are_counted() -> None:
    message = {"type": "human", "content": [{"type": "text", "text": "你好世界"}]}
    assert count_messages_tokens([message]) == count_text_tokens("你好世界") + 4
