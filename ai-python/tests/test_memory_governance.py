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
    assert indexed_global == [], "pending 共享记忆不得建向量（审核通过后由 Java 同步箱驱动）"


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
        _run(memory.write_agent_memory(record))# ---------------------------------------------------------------------------
# 八、私有记忆过期过滤（CLC-R1 / R1-A）
# ---------------------------------------------------------------------------

_AGENT_MEMORY_DDL = (
    "CREATE TABLE agent_memories ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, agent_id INTEGER NOT NULL, workspace_id INTEGER, "
    "category TEXT NOT NULL, content TEXT NOT NULL, "
    "source TEXT NOT NULL DEFAULT 'ai_auto', vector_id TEXT, "
    "expiry_type TEXT NOT NULL DEFAULT 'permanent', "
    "is_deleted INTEGER NOT NULL DEFAULT 0, "
    "version INTEGER NOT NULL DEFAULT 1, confidence TEXT, "
    "verified INTEGER NOT NULL DEFAULT 0, valid_until TEXT, acl TEXT, "
    "created_at TEXT, updated_at TEXT)"
)

_MEMORY_VECTORS_DDL = (
    "CREATE TABLE memory_vectors ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
    "memory_type TEXT NOT NULL, source_id INTEGER NOT NULL, agent_id INTEGER, "
    "chroma_id TEXT NOT NULL UNIQUE, collection_name TEXT NOT NULL, "
    "embedding_model TEXT NOT NULL, content_preview TEXT, "
    "source_version INTEGER NOT NULL DEFAULT 0, "
    "is_deleted INTEGER NOT NULL DEFAULT 0, created_at TEXT, updated_at TEXT)"
)


@pytest.fixture()
def memory_engine(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with engine.begin() as conn:
        conn.execute(text(_AGENT_MEMORY_DDL))
        conn.execute(text(_MEMORY_VECTORS_DDL))
    monkeypatch.setattr(memory, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


class _SyncVectorStore:
    def __init__(self) -> None:
        self.upserts: list[dict[str, Any]] = []
        self.deletes: list[dict[str, Any]] = []

    def global_collection_name(self, user_id: int) -> str:
        return f"user_{user_id}_global"

    def upsert_memory(self, **kwargs: Any) -> None:
        self.upserts.append(kwargs)

    def delete_vector(self, **kwargs: Any) -> None:
        self.deletes.append(kwargs)


def test_private_expired_memory_is_not_read_by_default(memory_engine) -> None:
    record = memory.AgentMemoryRecord(
        user_id=1,
        agent_id=10,
        category="experience",
        content="已过期的偏好",
        valid_until="2020-01-01 00:00:00",
    )
    memory_id = _run(memory.write_agent_memory(record))

    assert _run(memory.get_agent_memory(user_id=1, agent_id=10, memory_id=memory_id)) is None
    expired = _run(
        memory.get_agent_memory(
            user_id=1, agent_id=10, memory_id=memory_id, include_expired=True
        )
    )
    assert expired is not None and expired["content"] == "已过期的偏好"

    assert _run(memory.list_agent_memories(user_id=1, agent_id=10)) == []

    readable = _run(
        memory.read_agent_memory(
            owner_user_id=1,
            memory_id=memory_id,
            requester_user_id=1,
            requester_agent_id=10,
        )
    )
    assert readable is None
    readable_expired = _run(
        memory.read_agent_memory(
            owner_user_id=1,
            memory_id=memory_id,
            requester_user_id=1,
            requester_agent_id=10,
            include_expired=True,
        )
    )
    assert readable_expired is not None and readable_expired["content"] == "已过期的偏好"


# ---------------------------------------------------------------------------
# 九、共享记忆内部同步端点（vector-sync）
# ---------------------------------------------------------------------------


_SYNC_MAX_CONTENT = 2000


def _sync_body(**overrides: Any) -> dict[str, Any]:
    body = {
        "user_id": 1,
        "memory_id": 101,
        "action": "upsert",
        "content_version": 3,
        "content": "用户偏好深色主题",
        "category": "preference",
        "dedupe_key": "a" * 64,
    }
    body.update(overrides)
    return body


@pytest.fixture()
def internal_client(monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.core.config import settings
    from app.main import app

    key = "unit-internal-key"
    monkeypatch.setattr(settings, "internal_key", SecretStr(key))
    with TestClient(app) as client:
        yield client, {"X-Internal-Key": key}


def test_vector_sync_requires_internal_key(internal_client) -> None:
    client, _headers = internal_client
    response = client.post("/api/v1/memories/global/vector-sync", json=_sync_body())
    assert response.status_code == 403


def test_vector_sync_upsert_delegates_and_returns_applied(internal_client, monkeypatch) -> None:
    client, headers = internal_client
    calls: list[dict[str, Any]] = []

    async def _sync(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {
            "applied": True,
            "reason": None,
            "source_version": 3,
            "chroma_id": "global_memory:101",
        }

    monkeypatch.setattr(memory, "sync_global_memory_vector", _sync)

    response = client.post(
        "/api/v1/memories/global/vector-sync", headers=headers, json=_sync_body()
    )

    assert response.status_code == 200
    assert response.json()["data"]["applied"] is True
    assert calls == [
        {
            "user_id": 1,
            "memory_id": 101,
            "action": "upsert",
            "content_version": 3,
            "content": "用户偏好深色主题",
            "category": "preference",
        }
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"content": ""},
        {"content": "   "},
        {"content": None},
        {"content": "长" * (_SYNC_MAX_CONTENT + 1)},
        {"action": "delete", "content": "不该带正文"},
        {"action": "invalidate"},
        {"content_version": 0},
        {"dedupe_key": "not-a-sha256"},
    ],
)
def test_vector_sync_rejects_invalid_payload(
    internal_client, monkeypatch, overrides: dict[str, Any]
) -> None:
    client, headers = internal_client

    async def _must_not_call(**kwargs: Any) -> Any:  # pragma: no cover - 守卫
        raise AssertionError("非法请求不得进入核心同步函数")

    monkeypatch.setattr(memory, "sync_global_memory_vector", _must_not_call)

    response = client.post(
        "/api/v1/memories/global/vector-sync", headers=headers, json=_sync_body(**overrides)
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40001


def test_vector_sync_failure_is_explicit(internal_client, monkeypatch) -> None:
    client, headers = internal_client

    async def _boom(**kwargs: Any) -> Any:
        raise ApiError(50001, "向量同步不可用", http_status=500)

    monkeypatch.setattr(memory, "sync_global_memory_vector", _boom)

    response = client.post(
        "/api/v1/memories/global/vector-sync", headers=headers, json=_sync_body()
    )
    assert response.status_code == 500
    assert response.json()["code"] == 50001


# ---------------------------------------------------------------------------
# 十、同步核心：版本单调 / 删除传播 / 幂等
# ---------------------------------------------------------------------------


def _patch_sync_store(monkeypatch: pytest.MonkeyPatch) -> _SyncVectorStore:
    stub = _SyncVectorStore()
    monkeypatch.setattr("app.services.vector_store.global_collection_name", stub.global_collection_name)
    monkeypatch.setattr("app.services.vector_store.upsert_memory", stub.upsert_memory)
    monkeypatch.setattr("app.services.vector_store.delete_vector", stub.delete_vector)
    return stub


def test_sync_upsert_records_source_version_and_is_idempotent(memory_engine, monkeypatch) -> None:
    stub = _patch_sync_store(monkeypatch)

    first = _run(
        memory.sync_global_memory_vector(
            user_id=1,
            memory_id=101,
            action="upsert",
            content_version=3,
            content="用户偏好深色主题",
            category="preference",
        )
    )
    second = _run(
        memory.sync_global_memory_vector(
            user_id=1,
            memory_id=101,
            action="upsert",
            content_version=3,
            content="用户偏好深色主题",
            category="preference",
        )
    )

    assert first == {
        "applied": True,
        "reason": None,
        "source_version": 3,
        "chroma_id": "global_memory:101",
    }
    assert second["applied"] is True
    rows = memory._fetch_all(
        "SELECT source_version, is_deleted FROM memory_vectors WHERE source_id = 101",
        {},
    )
    assert len(rows) == 1, "同版本重复调用不得产生第二条 memory_vectors 行"
    assert rows[0]["source_version"] == 3
    assert rows[0]["is_deleted"] == 0
    assert stub.upserts[-1]["metadata"] == {
        "user_id": 1,
        "source_id": 101,
        "source_version": 3,
        "category": "preference",
    }


def test_sync_stale_version_does_not_overwrite(memory_engine, monkeypatch) -> None:
    stub = _patch_sync_store(monkeypatch)
    _run(
        memory.sync_global_memory_vector(
            user_id=1,
            memory_id=101,
            action="upsert",
            content_version=5,
            content="新正文",
        )
    )
    upserts_before = len(stub.upserts)

    stale = _run(
        memory.sync_global_memory_vector(
            user_id=1,
            memory_id=101,
            action="upsert",
            content_version=4,
            content="旧正文",
        )
    )

    assert stale == {
        "applied": False,
        "reason": "stale",
        "source_version": 5,
        "chroma_id": None,
    }
    assert len(stub.upserts) == upserts_before
    row = memory._fetch_one(
        "SELECT source_version FROM memory_vectors WHERE source_id = 101", {}
    )
    assert row["source_version"] == 5


def test_sync_delete_removes_vector_and_marks_row(memory_engine, monkeypatch) -> None:
    stub = _patch_sync_store(monkeypatch)
    _run(
        memory.sync_global_memory_vector(
            user_id=1,
            memory_id=101,
            action="upsert",
            content_version=3,
            content="将被删除",
        )
    )

    result = _run(
        memory.sync_global_memory_vector(
            user_id=1,
            memory_id=101,
            action="delete",
            content_version=4,
        )
    )

    assert result == {
        "applied": True,
        "reason": None,
        "source_version": 4,
        "chroma_id": None,
    }
    assert stub.deletes[-1] == {
        "collection_name": "user_1_global",
        "vector_id": "global_memory:101",
    }
    row = memory._fetch_one(
        "SELECT source_version, is_deleted FROM memory_vectors WHERE source_id = 101", {}
    )
    assert row["source_version"] == 4
    assert row["is_deleted"] == 1


def test_sync_delete_without_row_returns_zero_version(memory_engine, monkeypatch) -> None:
    _patch_sync_store(monkeypatch)

    result = _run(
        memory.sync_global_memory_vector(
            user_id=1, memory_id=404, action="delete", content_version=2
        )
    )

    assert result == {
        "applied": True,
        "reason": None,
        "source_version": 0,
        "chroma_id": None,
    }

# ---------------------------------------------------------------------------
# 十一、Java 权威回读客户端：分批 / 鉴权头 / 非 2xx fail-closed
# ---------------------------------------------------------------------------


class _ResolveResponse:
    def __init__(self, status_code: int, body: Any) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> Any:
        return self._body


class _ResolveHttpClient:
    def __init__(self, responses: list[_ResolveResponse]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def post(self, path: str, json: dict[str, Any]) -> _ResolveResponse:
        self.calls.append({"path": path, "json": json})
        return self.responses.pop(0)


def _patch_resolver_http(monkeypatch: pytest.MonkeyPatch, responses: list[_ResolveResponse]):
    from pydantic import SecretStr

    from app.core.config import settings

    fake = _ResolveHttpClient(responses)
    captured: list[dict[str, Any]] = []

    def _factory(**kwargs: Any):
        captured.append(kwargs)
        return fake

    monkeypatch.setattr(settings, "internal_key", SecretStr("unit-key"))
    monkeypatch.setattr("app.core.http.internal_async_client", _factory)
    return fake, captured


def _resolved_item(memory_id: int) -> dict[str, Any]:
    return {
        "memory_id": memory_id,
        "category": "preference",
        "content": f"正文-{memory_id}",
        "version": 2,
        "valid_until": None,
    }


def test_resolver_client_batches_32_and_sends_internal_key(monkeypatch) -> None:
    ids = list(range(1, 41))
    fake, captured = _patch_resolver_http(
        monkeypatch,
        [
            _ResolveResponse(200, {"code": 200, "data": {"items": [_resolved_item(1)]}}),
            _ResolveResponse(200, {"code": 200, "data": {"items": [_resolved_item(33)]}}),
        ],
    )

    result = _run(memory._resolve_global_memories_authority(7, ids))

    assert set(result) == {1, 33}
    from app.core.config import settings as _settings

    assert captured[0]["base_url"] == _settings.java_api_base_url.rstrip("/")
    assert captured[0]["headers"]["X-Internal-Key"] == "unit-key"
    assert [len(call["json"]["memory_ids"]) for call in fake.calls] == [32, 8]
    assert fake.calls[0]["json"]["user_id"] == 7


def test_resolver_client_non_2xx_raises(monkeypatch) -> None:
    _patch_resolver_http(
        monkeypatch, [_ResolveResponse(500, {"code": 50001, "data": None})]
    )

    with pytest.raises(ApiError) as exc:
        _run(memory._resolve_global_memories_authority(7, [1]))

    assert exc.value.http_status == 502


def test_resolver_client_missing_items_raises(monkeypatch) -> None:
    _patch_resolver_http(
        monkeypatch, [_ResolveResponse(200, {"code": 200, "data": {}})]
    )

    with pytest.raises(ApiError):
        _run(memory._resolve_global_memories_authority(7, [1]))

def test_record_vector_index_does_not_regress_source_version(memory_engine) -> None:
    common = dict(
        user_id=1,
        memory_type="global_memory",
        source_id=101,
        chroma_id="global_memory:101",
        collection_name="user_1_global",
        embedding_model="m",
        content_preview="正文",
    )
    _run(memory.record_vector_index(source_version=5, **common))
    _run(memory.record_vector_index(source_version=0, **common))

    row = memory._fetch_one(
        "SELECT source_version FROM memory_vectors WHERE chroma_id = 'global_memory:101'", {}
    )
    assert row["source_version"] == 5, "低版本索引写入不得回退 source_version"
