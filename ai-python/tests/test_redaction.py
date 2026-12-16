"""账本脱敏（P1-5）单测：只验证入库前的高置信度凭据替换，不改模型上下文原文。"""

from __future__ import annotations

import sys
from pathlib import Path

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.safety.redaction import REDACTED, scrub_secrets  # noqa: E402


def test_scrub_provider_tokens() -> None:
    text = "keys: sk-abcdefghijklmnop1234 AKIAABCDEFGHIJKLMNOP ghp_abcdefghijklmnopqrstuvwxyz0123"
    cleaned = scrub_secrets(text)
    assert "sk-abcdefghijklmnop1234" not in cleaned
    assert "AKIAABCDEFGHIJKLMNOP" not in cleaned
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123" not in cleaned
    assert cleaned.count(REDACTED) >= 3


def test_scrub_kv_keeps_key() -> None:
    cleaned = scrub_secrets('password="hunter2secret" api_key=abcd1234efgh')
    assert "hunter2secret" not in cleaned
    assert "abcd1234efgh" not in cleaned
    assert "password=" in cleaned
    assert "api_key=" in cleaned


def test_scrub_pem_block() -> None:
    text = (
        "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"
        "-----END PRIVATE KEY-----"
    )
    cleaned = scrub_secrets(text)
    assert "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" not in cleaned
    assert cleaned.strip() == REDACTED


def test_scrub_keeps_plain_text() -> None:
    text = "工作区里共有 3 个文件，路径是 /workspace/demo.txt"
    assert scrub_secrets(text) == text
    assert scrub_secrets("") == ""
