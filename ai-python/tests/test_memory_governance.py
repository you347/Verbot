"""本文件用途
------------
R-09P（记忆治理）单测：锁定 ``app/core/memory.py`` 的脱敏 / 条数与长度上限 /
去重 / fail-soft / 共享记忆 ``review_status=pending`` 行为。

覆盖
----
- 抽取提示词明确禁止密钥、密码、token、Authorization、身份证、银行卡；
- ``scrub_memory_content`` 纯函数：sk- / Bearer / 密码 / 身份证 / 银行卡样本命中；
- 私有 / 共享两条泳道：敏感条目整条丢弃，正常中文偏好保留；
- 审计日志只记类别与长度，**不回显密钥正文**；
- 单批条数上限 ≤5、单条长度上限 ≤500 字、空内容与重复内容去重；
- 共享记忆回调载荷携带 ``review_status="pending"``（R-09J 迁移列）；
- ``write_agent_memory`` 对敏感内容拒绝落库（私有记忆保持直连写入）；
- 私有写入失败 fail-soft，不影响整体抽取结果。

DB 依赖说明
-----------
全部用例使用 mock / 内存替身，**不连接 MySQL / Redis / Java / LLM**。

运行方式
--------
    py -3.14 -m pytest tests/test_memory_governance.py -q
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import memory  # noqa: E402

# 运行时拼接，避免源码中出现可被密钥扫描器命中的完整假 key。
FAKE_OPENAI_KEY = "sk-" + "abcdefgh12345678"
from app.schemas.common import ApiError  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------


class _FakeResp:
    def __init__(self, content: str) -> None:
        self.content = content


class _FakeModel:
    def __init__(self, content: str) -> None:
        self._content = content

    async def ainvoke(self, prompt: Any) -> _FakeResp:
        return _FakeResp(self._content)


class _FakeCallbackClient:
    def __init__(self, response: Optional[dict[str, Any]] = None) -> None:
        self.response = response if response is not None else {"data": 88}
        self.calls: list[dict[str, Any]] = []

    async def report_memory(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(dict(payload))
        return self.response


@pytest.fixture()
def fake_shared(monkeypatch: pytest.MonkeyPatch):
    def _apply(response: Optional[dict[str, Any]] = None) -> _FakeCallbackClient:
        client = _FakeCallbackClient(response)
        monkeypatch.setattr(
            "app.services.java_callback.get_java_callback_client", lambda: client
        )
        return client

    return _apply


@pytest.fixture()
def indexed_global(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _index(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(memory, "index_global_memory", _index)
    return calls


def _patch_llm(monkeypatch: pytest.MonkeyPatch, payload: Any) -> None:
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    monkeypatch.setattr(
        "app.core.llm.build_chat_model", lambda *a, **k: _FakeModel(raw)
    )


#: 敏感样本：``(预期类别, 文本)``
SENSITIVE_SAMPLES: tuple[tuple[str, str], ...] = (
    ("api_key", "用户常用 key 是 " + FAKE_OPENAI_KEY),
    ("bearer", "Authorization: Bearer abcdefgh12345678"),
    ("password", "我的密码是 P@ssw0rd123"),
    ("id_card", "身份证号 110101199003071234"),
    ("bank_card", "银行卡号 6222 0202 0000 1234 567"),
    ("secret", "access token: abcdef123456"),
)


# ---------------------------------------------------------------------------
# 一、提示词 + 纯函数
# ---------------------------------------------------------------------------


def test_extract_prompt_forbids_secret_material() -> None:
    prompt = memory._build_extract_prompt("用户：你好")
    assert "禁止抽取" in prompt
    for keyword in ("密钥", "密码", "token", "Authorization", "身份证", "银行卡"):
        assert keyword in prompt


def test_scrub_memory_content_reports_kind_without_leaking_value() -> None:
    cleaned, kinds = memory.scrub_memory_content("我的 key 是 " + FAKE_OPENAI_KEY)
    assert kinds == ("api_key",)
    assert "abcdefgh" not in cleaned
    assert "<redacted" in cleaned


# ---------------------------------------------------------------------------
# 二、私有 / 共享两泳道：敏感丢弃、正常中文保留
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "text"), SENSITIVE_SAMPLES)
def test_private_builder_drops_sensitive_items(kind: str, text: str) -> None:
    records = memory._build_agent_records(
        user_id=1,
        agent_id=10,
        workspace_id=None,
        items=[{"category": "experience", "content": text}],
    )
    assert records == []


@pytest.mark.parametrize(("kind", "text"), SENSITIVE_SAMPLES)
def test_shared_builder_drops_sensitive_items(kind: str, text: str) -> None:
    items = memory._build_shared_items([{"category": "preference", "content": text}])
    assert items == []


@pytest.mark.parametrize(("kind", "text"), SENSITIVE_SAMPLES)
def test_scrub_memory_content_hits_expected_kind(kind: str, text: str) -> None:
    _cleaned, kinds = memory.scrub_memory_content(text)
    assert kind in kinds


def test_private_builder_keeps_normal_chinese_preference() -> None:
    records = memory._build_agent_records(
        user_id=1,
        agent_id=10,
        workspace_id=9,
        items=[
            {"category": "task_preference", "content": "用户偏好中文回答，喜欢简洁风格"},
            {"category": "experience", "content": "用户习惯先看结论再看细节"},
        ],
    )
    assert [record.content for record in records] == [
        "用户偏好中文回答，喜欢简洁风格",
        "用户习惯先看结论再看细节",
    ]


def test_shared_builder_keeps_normal_chinese_preference() -> None:
    items = memory._build_shared_items(
        [{"category": "preference", "content": "喜欢在周末跑步"}]
    )
    assert items == [{"category": "preference", "content": "喜欢在周末跑步"}]


# ---------------------------------------------------------------------------
# 三、审计日志：只记类别/长度，不记正文
# ---------------------------------------------------------------------------


def test_secret_drop_audit_log_has_no_content(caplog: pytest.LogCaptureFixture) -> None:
    secret = FAKE_OPENAI_KEY
    caplog.set_level(logging.WARNING, logger="app.core.memory")

    memory._build_agent_records(
        user_id=1,
        agent_id=10,
        workspace_id=None,
        items=[{"category": "experience", "content": f"我的 key 是 {secret}"}],
    )

    logged = caplog.text
    assert "api_key" in logged
    assert "length=" in logged
    assert secret not in logged
    assert "abcdefgh" not in logged


# ---------------------------------------------------------------------------
# 四、条数 / 长度 / 空内容 / 重复去重
# ---------------------------------------------------------------------------


def test_private_builder_caps_items_at_five() -> None:
    items = [
        {"category": "experience", "content": f"第{i}条经验"} for i in range(8)
    ]
    records = memory._build_agent_records(
        user_id=1, agent_id=10, workspace_id=None, items=items
    )
    assert len(records) == memory.MEMORY_EXTRACT_MAX_ITEMS == 5
    assert [record.content for record in records] == [f"第{i}条经验" for i in range(5)]


def test_shared_builder_caps_items_at_five() -> None:
    items = [{"category": "habit", "content": f"习惯{i}"} for i in range(7)]
    assert len(memory._build_shared_items(items)) == 5


def test_private_builder_truncates_long_content() -> None:
    records = memory._build_agent_records(
        user_id=1,
        agent_id=10,
        workspace_id=None,
        items=[{"category": "experience", "content": "长" * 800}],
    )
    assert len(records) == 1
    assert len(records[0].content) == memory.MEMORY_EXTRACT_MAX_CHARS == 500


def test_shared_builder_truncates_long_content() -> None:
    items = memory._build_shared_items(
        [{"category": "special_memory", "content": "记" * 620}]
    )
    assert len(items) == 1
    assert len(items[0]["content"]) == 500


def test_builders_drop_empty_content() -> None:
    records = memory._build_agent_records(
        user_id=1,
        agent_id=10,
        workspace_id=None,
        items=[{"category": "experience", "content": "   "}, {"category": "experience"}],
    )
    assert records == []
    assert memory._build_shared_items([{"category": "habit", "content": ""}]) == []


def test_private_builder_dedupes_repeated_content() -> None:
    records = memory._build_agent_records(
        user_id=1,
        agent_id=10,
        workspace_id=None,
        items=[
            {"category": "experience", "content": "用户偏好中文回答"},
            {"category": "experience", "content": "  用户偏好中文回答  "},
            {"category": "experience", "content": "用户偏好中文回答。"},
        ],
    )
    assert [record.content for record in records] == ["用户偏好中文回答", "用户偏好中文回答。"]


def test_shared_builder_dedupes_repeated_content() -> None:
    items = memory._build_shared_items(
        [
            {"category": "preference", "content": "喜欢深色主题"},
            {"category": "preference", "content": "喜欢深色主题"},
        ]
    )
    assert items == [{"category": "preference", "content": "喜欢深色主题"}]


# ---------------------------------------------------------------------------
# 五、共享记忆：review_status=pending / 落库前再 scrub / fail-soft
# ---------------------------------------------------------------------------


def test_store_shared_memories_marks_pending(
    fake_shared, indexed_global: list[dict[str, Any]]
) -> None:
    client = fake_shared({"data": 501})
    ids = _run(
        memory._store_shared_memories(
            user_id=1,
            agent_id=10,
            items=[{"category": "preference", "content": "喜欢深色主题"}],
        )
    )

    assert ids == [501]
    assert client.calls == [
        {
            "user_id": 1,
            "agent_id": 10,
            "category": "preference",
            "content": "喜欢深色主题",
            "review_status": "pending",
        }
    ]
    assert client.calls[0]["review_status"] == memory.MEMORY_REVIEW_STATUS_PENDING
    assert indexed_global == [
        {
            "user_id": 1,
            "memory_id": 501,
            "content": "喜欢深色主题",
            "category": "preference",
        }
    ]


def test_store_shared_memories_scrubs_direct_calls(fake_shared, indexed_global) -> None:
    client = fake_shared({"data": 1})
    ids = _run(
        memory._store_shared_memories(
            user_id=1,
            agent_id=10,
            items=[{"category": "preference", "content": "我的密码是 P@ssw0rd123"}],
        )
    )
    assert ids == []
    assert client.calls == []
    assert indexed_global == []


def test_store_shared_memories_is_fail_soft(monkeypatch, indexed_global) -> None:
    class _Boom:
        async def report_memory(self, payload: dict[str, Any]) -> Any:
            raise RuntimeError("java down")

    monkeypatch.setattr(
        "app.services.java_callback.get_java_callback_client", lambda: _Boom()
    )
    ids = _run(
        memory._store_shared_memories(
            user_id=1,
            agent_id=10,
            items=[{"category": "habit", "content": "每天跑步"}],
        )
    )
    assert ids == []
    assert indexed_global == []


# ---------------------------------------------------------------------------
# 六、抽取全链路：两泳道同时 scrub、共享 pending、私有写入 fail-soft
# ---------------------------------------------------------------------------


def test_extract_and_store_scrubs_both_lanes_and_marks_pending(
    monkeypatch, fake_shared, indexed_global
) -> None:
    _patch_llm(
        monkeypatch,
        {
            "private": [
                {"category": "experience", "content": "用户喜欢用 Python 写脚本"},
                {"category": "experience", "content": "密钥是 " + FAKE_OPENAI_KEY},
            ],
            "shared": [
                {"category": "preference", "content": "偏好中文界面"},
                {"category": "preference", "content": "身份证号 110101199003071234"},
            ],
        },
    )
    written: list[Any] = []

    async def _write(record: Any) -> int:
        written.append(record)
        return len(written)

    monkeypatch.setattr(memory, "write_agent_memory", _write)
    client = fake_shared({"data": 900})

    ids = _run(
        memory.extract_and_store_memories(
            user_id=1,
            agent_id=10,
            conversation=[{"role": "user", "content": "x"}],
        )
    )

    assert ids == [1]
    assert [record.content for record in written] == ["用户喜欢用 Python 写脚本"]
    assert [call["content"] for call in client.calls] == ["偏好中文界面"]
    assert client.calls[0]["review_status"] == "pending"


def test_extract_and_store_is_fail_soft_on_private_write_error(
    monkeypatch, fake_shared
) -> None:
    _patch_llm(
        monkeypatch,
        {"private": [{"category": "experience", "content": "会被丢弃"}], "shared": []},
    )

    async def _boom(record: Any) -> int:
        raise RuntimeError("db down")

    monkeypatch.setattr(memory, "write_agent_memory", _boom)

    ids = _run(
        memory.extract_and_store_memories(
            user_id=1,
            agent_id=10,
            conversation=[{"role": "user", "content": "x"}],
        )
    )
    assert ids == []


# ---------------------------------------------------------------------------
# 七、私有直连写入：同样 scrub（命中拒绝落库）
# ---------------------------------------------------------------------------


def test_write_agent_memory_rejects_sensitive_content(monkeypatch) -> None:
    async def _should_not_execute(*a: Any, **k: Any) -> Any:  # pragma: no cover - 守卫
        raise AssertionError("敏感内容不应落库")

    monkeypatch.setattr(memory, "_execute", _should_not_execute)

    record = memory.AgentMemoryRecord(
        user_id=1,
        agent_id=10,
        category="experience",
        content="我的密码是 P@ssw0rd123",
    )
    with pytest.raises(ApiError):
        _run(memory.write_agent_memory(record))