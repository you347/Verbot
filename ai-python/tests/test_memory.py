"""本文件用途
------------
M1-C（记忆：私有长期 + 元数据/版本/并发 + 字段级 ACL）单测，锁定
``app/core/memory.py`` 的私有长期记忆读写、乐观锁与 ACL 行为。

覆盖（对应任务书测试 2、9）
--------------------------
- ACL 纯函数：条目级（private/explicit/workspace/public）+ 字段级裁剪；
- 私有长期记忆：写入 / 属主读 / 列表 / 软删（``is_deleted=1``）round trip；
- 元数据：``version``/``confidence``/``verified``/``valid_until`` 落库与回读；
- 过期项默认不再复用（``valid_until`` 过滤）；
- **A 无法读 B 的私有记忆**：跨 Agent 未授权 → ``MemoryAccessDeniedError``（程序拒绝）；
- **字段级未授权访问被拒**：显式请求受限字段 → ``MemoryAccessDeniedError``；
- **并发更新无静默覆盖**：版本号乐观锁（``WHERE version=?``），陈旧写入被拒 / 重读重试；
- 记忆提取（LLM）降级与 JSON 解析（monkeypatch ``app.core.llm.build_chat_model``）。

DB 依赖说明
-----------
本机 MySQL 未运行。全部用例使用 **SQLAlchemy + SQLite 内存库** 作为
``memory.get_engine`` 的替身（fake），**不连接真实 MySQL**。

运行方式
--------
    & "<micromamba/conda>" run -p verbot python -m pytest tests/test_memory.py -v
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

from app.core import memory  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# SQLAlchemy + SQLite 内存库替身（fake，不连真实 MySQL）
# ---------------------------------------------------------------------------

_DDL = (
    "CREATE TABLE agent_memories ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "agent_id INTEGER NOT NULL, "
    "workspace_id INTEGER, "
    "category TEXT NOT NULL, "
    "content TEXT NOT NULL, "
    "source TEXT NOT NULL DEFAULT 'ai_auto', "
    "vector_id TEXT, "
    "expiry_type TEXT NOT NULL DEFAULT 'permanent', "
    "is_deleted INTEGER NOT NULL DEFAULT 0, "
    "version INTEGER NOT NULL DEFAULT 1, "
    "confidence TEXT, "
    "verified INTEGER NOT NULL DEFAULT 0, "
    "valid_until TEXT, "
    "acl TEXT, "
    "created_at TEXT, "
    "updated_at TEXT)"
)


@pytest.fixture()
def sqlite_engine(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with engine.begin() as conn:
        conn.execute(text(_DDL))
    monkeypatch.setattr(memory, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


def _record(**overrides: Any) -> memory.AgentMemoryRecord:
    base: dict[str, Any] = {
        "user_id": 1,
        "agent_id": 10,
        "category": "experience",
        "content": "默认记忆内容",
    }
    base.update(overrides)
    return memory.AgentMemoryRecord(**base)


# ---------------------------------------------------------------------------
# 一、ACL 纯函数（条目级 + 字段级）
# ---------------------------------------------------------------------------


def test_normalize_acl_defaults_to_private() -> None:
    acl = memory.normalize_acl(None)
    assert acl == {"entry": {"scope": "private", "agents": []}, "fields": {}}


def test_normalize_acl_rejects_unknown_scope() -> None:
    acl = memory.normalize_acl({"entry": {"scope": "bogus"}, "fields": {"content": 3}})
    assert acl["entry"]["scope"] == "private"
    assert acl["fields"]["content"] == [3]


def test_entry_scope_private_denies_other_agent() -> None:
    assert not memory.can_read_entry(
        None,
        requester_user_id=1,
        requester_agent_id=99,
        owner_user_id=1,
        owner_agent_id=10,
    )


def test_entry_scope_private_allows_owner() -> None:
    assert memory.can_read_entry(
        None,
        requester_user_id=1,
        requester_agent_id=10,
        owner_user_id=1,
        owner_agent_id=10,
    )


def test_entry_scope_explicit_and_workspace_and_public() -> None:
    acl = {"entry": {"scope": "explicit", "agents": [7, 8]}}
    assert memory.can_read_entry(
        acl, requester_user_id=1, requester_agent_id=7, owner_user_id=1, owner_agent_id=10
    )
    assert not memory.can_read_entry(
        acl, requester_user_id=1, requester_agent_id=9, owner_user_id=1, owner_agent_id=10
    )

    ws_acl = {"entry": {"scope": "workspace"}}
    assert memory.can_read_entry(
        ws_acl,
        requester_user_id=1,
        requester_agent_id=11,
        owner_user_id=1,
        owner_agent_id=10,
        workspace_id=5,
        requester_workspace_id=5,
    )
    assert not memory.can_read_entry(
        ws_acl,
        requester_user_id=1,
        requester_agent_id=11,
        owner_user_id=1,
        owner_agent_id=10,
        workspace_id=5,
        requester_workspace_id=6,
    )

    pub_acl = {"entry": {"scope": "public"}}
    assert memory.can_read_entry(
        pub_acl, requester_user_id=1, requester_agent_id=11, owner_user_id=1, owner_agent_id=10
    )
    assert not memory.can_read_entry(
        pub_acl, requester_user_id=2, requester_agent_id=11, owner_user_id=1, owner_agent_id=10
    )


def test_field_level_restriction() -> None:
    acl = {"entry": {"scope": "explicit", "agents": [2]}, "fields": {"content": [3]}}
    # 条目可读、content 未授权
    assert memory.is_field_readable(
        acl, "content", entry_readable=True, requester_agent_id=2
    ) is False
    # 未声明的字段继承条目结论 → 可见
    assert memory.is_field_readable(
        acl, "confidence", entry_readable=True, requester_agent_id=2
    ) is True
    # 属主始终全可见
    assert memory.is_field_readable(
        acl, "content", entry_readable=True, requester_agent_id=10, is_owner=True
    ) is True


def test_assert_field_readable_raises_for_unauthorized() -> None:
    acl = {"entry": {"scope": "public"}, "fields": {"content": [3]}}
    with pytest.raises(memory.MemoryAccessDeniedError) as exc:
        memory.assert_field_readable(
            acl, "content", entry_readable=True, requester_agent_id=2
        )
    assert exc.value.code == ErrorCode.FORBIDDEN
    assert exc.value.field == "content"


# ---------------------------------------------------------------------------
# 二、私有长期记忆：写入 / 读 / 列表 / 软删
# ---------------------------------------------------------------------------


def test_write_and_get_roundtrip(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record(content="喜欢简洁回复")))
    assert mid == 1

    row = _run(memory.get_agent_memory(user_id=1, agent_id=10, memory_id=mid))
    assert row is not None
    assert row["content"] == "喜欢简洁回复"
    assert row["category"] == "experience"
    assert row["source"] == "ai_auto"
    assert row["is_deleted"] == 0
    assert row["version"] == 1


def test_metadata_persisted_and_read_back(sqlite_engine) -> None:
    acl = {"entry": {"scope": "explicit", "agents": [2]}, "fields": {"content": [2]}}
    mid = _run(
        memory.write_agent_memory(
            _record(
                content="带元数据的记忆",
                workspace_id=5,
                confidence="high",
                verified=True,
                valid_until="2999-01-01 00:00:00",
                acl=acl,
            )
        )
    )
    row = _run(memory.get_agent_memory(user_id=1, agent_id=10, memory_id=mid))
    assert row is not None
    assert row["workspace_id"] == 5
    assert row["confidence"] == "high"
    assert row["verified"] == 1
    assert row["valid_until"] == "2999-01-01 00:00:00"
    assert row["acl"] == acl


def test_list_filters_deleted_and_expired(sqlite_engine) -> None:
    _run(memory.write_agent_memory(_record(content="长期有效")))
    expired = _run(
        memory.write_agent_memory(_record(content="已过期", valid_until="2000-01-01 00:00:00"))
    )
    deleted = _run(memory.write_agent_memory(_record(content="将被软删")))

    ids = [r["id"] for r in _run(memory.list_agent_memories(user_id=1, agent_id=10))]
    assert expired not in ids
    assert deleted in ids

    _run(memory.delete_agent_memory(user_id=1, memory_id=deleted, agent_id=10))
    rows = _run(memory.list_agent_memories(user_id=1, agent_id=10))
    ids = [r["id"] for r in rows]
    assert deleted not in ids
    assert all(r["content"] != "已过期" for r in rows)

    # 显式包含过期项 / 软删项
    raw = _run(
        memory.list_agent_memories(
            user_id=1, agent_id=10, include_deleted=True, include_expired=True
        )
    )
    assert {r["id"] for r in raw} == {1, expired, deleted}


def test_soft_delete_marks_is_deleted(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record()))
    _run(memory.delete_agent_memory(user_id=1, memory_id=mid, agent_id=10))
    row = _run(
        memory.get_agent_memory(user_id=1, agent_id=10, memory_id=mid, include_deleted=True)
    )
    assert row is not None
    assert row["is_deleted"] == 1
    assert row["version"] == 2  # 软删同时提升版本，令旧版本写入失效
    assert _run(memory.get_agent_memory(user_id=1, agent_id=10, memory_id=mid)) is None


def test_user_isolation_on_list(sqlite_engine) -> None:
    _run(memory.write_agent_memory(_record(user_id=1, content="u1")))
    _run(memory.write_agent_memory(_record(user_id=2, content="u2")))
    rows = _run(memory.list_agent_memories(user_id=1, agent_id=10))
    assert [r["content"] for r in rows] == ["u1"]


# ---------------------------------------------------------------------------
# 三、私有隔离 + 字段级 ACL（测试 2）
# ---------------------------------------------------------------------------


def test_other_agent_cannot_read_private_memory(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record(agent_id=10, content="A 的隐私")))
    with pytest.raises(memory.MemoryAccessDeniedError) as exc:
        _run(
            memory.read_agent_memory(
                owner_user_id=1,
                memory_id=mid,
                requester_user_id=1,
                requester_agent_id=99,
            )
        )
    assert exc.value.code == ErrorCode.FORBIDDEN


def test_explicit_grant_allows_entry_but_masks_restricted_field(sqlite_engine) -> None:
    acl = {"entry": {"scope": "explicit", "agents": [99]}, "fields": {"content": [99]}}
    mid = _run(memory.write_agent_memory(_record(agent_id=10, content="可部分共享", acl=acl)))

    shared = _run(
        memory.read_agent_memory(
            owner_user_id=1,
            memory_id=mid,
            requester_user_id=1,
            requester_agent_id=99,
        )
    )
    assert shared is not None
    assert shared["content"] == "可部分共享"

    # 字段级：把 content 限制给别的 Agent，则请求方读到但拿不到 content
    acl2 = {"entry": {"scope": "explicit", "agents": [99]}, "fields": {"content": [123]}}
    mid2 = _run(memory.write_agent_memory(_record(agent_id=10, content="受限内容", acl=acl2)))
    masked = _run(
        memory.read_agent_memory(
            owner_user_id=1,
            memory_id=mid2,
            requester_user_id=1,
            requester_agent_id=99,
        )
    )
    assert masked is not None
    assert "content" not in masked
    assert masked["id"] == mid2

    # 显式请求未授权字段 → 程序拒绝
    with pytest.raises(memory.MemoryAccessDeniedError):
        _run(
            memory.read_agent_memory(
                owner_user_id=1,
                memory_id=mid2,
                requester_user_id=1,
                requester_agent_id=99,
                fields=["content"],
            )
        )


def test_owner_reads_all_fields(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record(agent_id=10, content="属主可见")))
    row = _run(
        memory.read_agent_memory(
            owner_user_id=1,
            memory_id=mid,
            requester_user_id=1,
            requester_agent_id=10,
        )
    )
    assert row is not None
    assert row["content"] == "属主可见"


# ---------------------------------------------------------------------------
# 四、并发：版本号乐观锁（测试 9）
# ---------------------------------------------------------------------------


def test_stale_update_without_retry_is_rejected(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record(content="v1")))
    # 第一次更新成功（version 1 → 2）
    _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=mid,
            changes={"content": "v2"},
            expected_version=1,
        )
    )
    # 拿着陈旧 version=1 再更新，且禁止重试 → 冲突（不得静默覆盖）
    with pytest.raises(memory.MemoryConflictError) as exc:
        _run(
            memory.update_agent_memory(
                user_id=1,
                agent_id=10,
                memory_id=mid,
                changes={"content": "陈旧写入"},
                expected_version=1,
                max_retries=0,
            )
        )
    assert exc.value.http_status == 409
    row = _run(memory.get_agent_memory(user_id=1, agent_id=10, memory_id=mid))
    assert row is not None
    assert row["content"] == "v2"  # 未被陈旧写入覆盖
    assert row["version"] == 2


def test_optimistic_lock_retries_and_preserves_other_field(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record(content="v1", confidence="low")))
    # 并发方先改了 confidence → version 1 → 2
    _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=mid,
            changes={"confidence": "high"},
            expected_version=1,
        )
    )
    # 我方带陈旧 version 更新 content，默认自动重读重试 → 成功且保留对方改动
    row = _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=mid,
            changes={"content": "v2"},
            expected_version=1,
        )
    )
    assert row["content"] == "v2"
    assert row["confidence"] == "high"  # 未静默覆盖对方字段
    assert row["version"] == 3


def test_update_rejects_forbidden_fields(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record()))
    with pytest.raises(ApiError) as exc:
        _run(
            memory.update_agent_memory(
                user_id=1,
                agent_id=10,
                memory_id=mid,
                changes={"version": 99},  # 禁止直接改 version（绕过乐观锁）
                expected_version=1,
            )
        )
    assert exc.value.code == ErrorCode.PARAM_INVALID


def test_update_applies_acl_and_verified(sqlite_engine) -> None:
    mid = _run(memory.write_agent_memory(_record()))
    acl = {"entry": {"scope": "explicit", "agents": [3]}}
    row = _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=mid,
            changes={"acl": acl, "verified": True},
            expected_version=1,
        )
    )
    assert row["acl"] == acl
    assert row["verified"] == 1


# ---------------------------------------------------------------------------
# 五、校验
# ---------------------------------------------------------------------------


def test_write_rejects_invalid_category() -> None:
    with pytest.raises(ApiError) as exc:
        _run(memory.write_agent_memory(_record(category="bogus")))
    assert exc.value.code == ErrorCode.PARAM_INVALID


def test_write_rejects_invalid_confidence() -> None:
    with pytest.raises(ApiError):
        _run(memory.write_agent_memory(_record(confidence="maybe")))


def test_write_rejects_empty_content() -> None:
    with pytest.raises(ApiError):
        _run(memory.write_agent_memory(_record(content="")))


# ---------------------------------------------------------------------------
# 六、记忆提取（LLM）
# ---------------------------------------------------------------------------


class _FakeModel:
    def __init__(self, content: str) -> None:
        self._content = content
        self.calls = 0

    async def ainvoke(self, messages: Any):
        self.calls += 1

        class _Resp:
            content = self._content

        return _Resp()


@pytest.fixture()
def patch_llm(monkeypatch: pytest.MonkeyPatch):
    def _apply(content: str = "[]"):
        model = _FakeModel(content)
        monkeypatch.setattr("app.core.llm.build_chat_model", lambda *a, **k: model)
        return model

    return _apply


def test_extract_memories_parses_json(patch_llm) -> None:
    patch_llm(
        '[{"category": "experience", "content": "用户偏好深色主题", "confidence": "high"},'
        ' {"category": "bogus", "content": "丢弃"}]'
    )
    records = _run(
        memory.extract_memories(
            user_id=1,
            agent_id=10,
            conversation=[{"role": "user", "content": "我喜欢深色主题"}],
        )
    )
    assert len(records) == 1
    assert records[0].content == "用户偏好深色主题"
    assert records[0].confidence == "high"
    assert records[0].source == "ai_auto"


def test_extract_memories_tolerates_code_fence(patch_llm) -> None:
    patch_llm('```json\n[{"category": "task_preference", "content": "用中文回复"}]\n```')
    records = _run(
        memory.extract_memories(user_id=1, agent_id=10, conversation=[{"role": "user", "content": "x"}])
    )
    assert [r.content for r in records] == ["用中文回复"]


def test_extract_memories_degrades_on_llm_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*a: Any, **k: Any):
        raise RuntimeError("模型不可用")

    monkeypatch.setattr("app.core.llm.build_chat_model", _boom)
    records = _run(
        memory.extract_memories(user_id=1, agent_id=10, conversation=[{"role": "user", "content": "x"}])
    )
    assert records == []


def test_extract_memories_empty_conversation_skips_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    def _should_not_call(*a: Any, **k: Any):  # pragma: no cover - 守卫
        raise AssertionError("空对话不应调用 LLM")

    monkeypatch.setattr("app.core.llm.build_chat_model", _should_not_call)
    assert _run(memory.extract_memories(user_id=1, agent_id=10, conversation=[])) == []


def test_extract_and_store_writes_private_long_term(sqlite_engine, patch_llm) -> None:
    patch_llm('[{"category": "experience", "content": "记住这点"}]')
    ids = _run(
        memory.extract_and_store_memories(
            user_id=1,
            agent_id=10,
            conversation=[{"role": "user", "content": "记住这点"}],
        )
    )
    assert len(ids) == 1
    rows = _run(memory.list_agent_memories(user_id=1, agent_id=10))
    assert [r["content"] for r in rows] == ["记住这点"]


# ---------------------------------------------------------------------------
# 七、一次抽取双段解析 + 共享记忆回调（global_memories）
# ---------------------------------------------------------------------------


def test_parse_extract_payload_splits_private_and_shared() -> None:
    private, shared = memory._parse_extract_payload(
        '{"private": [{"category": "experience", "content": "私有"}],'
        ' "shared": [{"category": "preference", "content": "共享"}]}'
    )
    assert [item["content"] for item in private] == ["私有"]
    assert [item["content"] for item in shared] == ["共享"]


def test_parse_extract_payload_treats_bare_array_as_private() -> None:
    private, shared = memory._parse_extract_payload(
        '[{"category": "experience", "content": "旧格式"}]'
    )
    assert [item["content"] for item in private] == ["旧格式"]
    assert shared == []


def test_parse_extract_payload_empty_result() -> None:
    assert memory._parse_extract_payload('{"private": [], "shared": []}') == ([], [])
    assert memory._parse_extract_payload("") == ([], [])
    assert memory._parse_extract_payload("不是 JSON") == ([], [])


def test_parse_extract_payload_drops_non_dict_items() -> None:
    private, shared = memory._parse_extract_payload(
        '{"private": ["字符串", {"content": "有效"}], "shared": null}'
    )
    assert [item["content"] for item in private] == ["有效"]
    assert shared == []


def test_build_shared_items_filters_global_categories() -> None:
    items = memory._build_shared_items(
        [
            {"category": "preference", "content": "偏好中文"},
            {"category": "experience", "content": "私有分类应丢弃"},
            {"category": "habit", "content": "   "},
            {"category": "habit", "content": "每天跑步"},
        ]
    )
    assert items == [
        {"category": "preference", "content": "偏好中文"},
        {"category": "habit", "content": "每天跑步"},
    ]


class _FakeCallbackClient:
    def __init__(self, response: Any = None, error: Optional[Exception] = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def report_memory(self, payload: dict[str, Any]) -> Any:
        self.calls.append(payload)
        if self.error is not None:
            raise self.error
        return self.response


@pytest.fixture()
def shared_callback(monkeypatch: pytest.MonkeyPatch):
    def _apply(
        response: Any = None, error: Optional[Exception] = None
    ) -> _FakeCallbackClient:
        client = _FakeCallbackClient(response=response, error=error)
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


@pytest.fixture()
def private_sync(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []

    async def _sync(**kwargs: Any) -> None:
        calls.append(kwargs["memory_id"])

    monkeypatch.setattr(memory, "_sync_agent_memory_vector", _sync)
    return calls


def test_store_shared_memories_indexes_returned_id(
    shared_callback, indexed_global: list[dict[str, Any]]
) -> None:
    client = shared_callback(response={"code": 0, "message": "成功", "data": 501})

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
            # R-09：AI 抽取写入的共享记忆默认待审核（R-09J 迁移列）
            "review_status": "pending",
        }
    ]
    assert indexed_global == [
        {
            "user_id": 1,
            "memory_id": 501,
            "content": "喜欢深色主题",
            "category": "preference",
        }
    ]


def test_store_shared_memories_is_fail_soft_on_callback_error(
    shared_callback, indexed_global: list[dict[str, Any]]
) -> None:
    shared_callback(error=RuntimeError("java down"))

    ids = _run(
        memory._store_shared_memories(
            user_id=1,
            agent_id=10,
            items=[{"category": "habit", "content": "每天跑步"}],
        )
    )

    assert ids == []
    assert indexed_global == []


@pytest.mark.parametrize(
    "response",
    [
        {"data": None},
        {"data": "abc"},
        {"data": 0},
        {"data": -3},
        {},
    ],
)
def test_store_shared_memories_skips_without_usable_id(
    shared_callback, indexed_global: list[dict[str, Any]], response: dict[str, Any]
) -> None:
    shared_callback(response=response)

    ids = _run(
        memory._store_shared_memories(
            user_id=1,
            agent_id=10,
            items=[{"category": "habit", "content": "每天跑步"}],
        )
    )

    assert ids == []
    assert indexed_global == []


def test_store_shared_memories_returns_empty_for_no_items(indexed_global) -> None:
    assert _run(memory._store_shared_memories(user_id=1, agent_id=10, items=[])) == []
    assert indexed_global == []


def test_extract_and_store_routes_shared_through_callback(
    sqlite_engine,
    patch_llm,
    shared_callback,
    indexed_global: list[dict[str, Any]],
    private_sync: list[int],
) -> None:
    patch_llm(
        '{"private": [{"category": "experience", "content": "私有记忆"}],'
        ' "shared": [{"category": "preference", "content": "偏好中文"}]}'
    )
    shared_callback(response={"data": 777})

    ids = _run(
        memory.extract_and_store_memories(
            user_id=1,
            agent_id=10,
            conversation=[{"role": "user", "content": "x"}],
        )
    )

    assert len(ids) == 1
    assert private_sync == ids
    rows = _run(memory.list_agent_memories(user_id=1, agent_id=10))
    assert [r["content"] for r in rows] == ["私有记忆"]
    assert indexed_global == [
        {"user_id": 1, "memory_id": 777, "content": "偏好中文", "category": "preference"}
    ]


def test_extract_and_store_skips_shared_when_empty(sqlite_engine, patch_llm, shared_callback) -> None:
    patch_llm('{"private": [], "shared": []}')
    client = shared_callback(response={"data": 777})

    ids = _run(
        memory.extract_and_store_memories(
            user_id=1,
            agent_id=10,
            conversation=[{"role": "user", "content": "x"}],
        )
    )

    assert ids == []
    assert client.calls == []