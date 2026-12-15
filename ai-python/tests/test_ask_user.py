"""ask_user 核心：问题归一化、幂等作答与状态。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import ask_user  # noqa: E402


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str):
        return self.data.get(key)

    async def set(self, key: str, value: str, ex=None, nx=False):
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True

    async def delete(self, key: str):
        self.data.pop(key, None)

    async def aclose(self) -> None:
        pass


def run(coro):
    return asyncio.run(coro)


def test_normalize_questions_limits_and_defaults() -> None:
    items = ask_user.normalize_questions(
        [
            {"question": "目标平台？", "options": ["Windows", "macOS"], "default": "Windows"},
            {"slot": "lang", "question": "语言？"},
            "第三问",
            "第四问被截断",
        ]
    )
    assert len(items) == 3
    assert items[0]["slot"] == "q1"
    assert items[0]["defaultIfSkipped"] == "Windows"
    assert items[1]["slot"] == "lang"


def test_normalize_requires_non_empty() -> None:
    with pytest.raises(ask_user.AskUserError):
        ask_user.normalize_questions([])


def test_resume_is_idempotent_and_token_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    monkeypatch.setattr(ask_user, "_redis", lambda: redis)
    ctx = {
        "task_id": 7,
        "token": "ask-7-abc",
        "status": "awaiting_input",
        "card": {"cardId": "c1", "resumeToken": "ask-7-abc", "questions": []},
    }
    redis.data[ask_user.ASK_CONTEXT_KEY.format(task_id=7)] = json.dumps(ctx)

    first = run(
        ask_user.resume_ask(
            task_id=7, resume_token="ask-7-abc", slot_patch={"os": "Windows"}
        )
    )
    assert first["ok"] is True
    assert first["status"] == "resolved"

    second = run(ask_user.resume_ask(task_id=7, resume_token="ask-7-abc"))
    assert second["duplicate"] is True

    with pytest.raises(ask_user.AskUserError):
        run(ask_user.resume_ask(task_id=7, resume_token="wrong"))


def test_has_pending_reflects_status(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    monkeypatch.setattr(ask_user, "_redis", lambda: redis)
    key = ask_user.ASK_CONTEXT_KEY.format(task_id=8)
    redis.data[key] = json.dumps({"task_id": 8, "status": "awaiting_input", "token": "t"})
    assert run(ask_user.has_pending(8)) is True
    redis.data[key] = json.dumps({"task_id": 8, "status": "resolved", "token": "t"})
    assert run(ask_user.has_pending(8)) is False


def test_wait_timeout_marks_expired_and_rejects_late_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超时边界：置 expired 后迟到的作答必须被拒绝，不能把状态改回 resolved。"""
    redis = FakeRedis()
    monkeypatch.setattr(ask_user, "_redis", lambda: redis)
    ctx = {
        "task_id": 9,
        "token": "ask-9-xyz",
        "status": "awaiting_input",
        "card": {"cardId": "c9", "resumeToken": "ask-9-xyz", "questions": []},
    }
    ctx_key = ask_user.ASK_CONTEXT_KEY.format(task_id=9)
    redis.data[ctx_key] = json.dumps(ctx)

    with pytest.raises(ask_user.AskUserError):
        run(ask_user.wait_for_answer(ctx, timeout_seconds=0.01))

    stored = json.loads(redis.data[ctx_key])
    assert stored["status"] == "expired"
    assert "expired_at" in stored
    answer_key = ask_user.ASK_ANSWER_KEY.format(token="ask-9-xyz")
    assert answer_key not in redis.data

    with pytest.raises(ask_user.AskUserError):
        run(ask_user.resume_ask(task_id=9, resume_token="ask-9-xyz", slot_patch={"a": "b"}))
    assert answer_key not in redis.data
    assert json.loads(redis.data[ctx_key])["status"] == "expired"