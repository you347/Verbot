"""本文件用途
------------
P3 / T29 向量索引专项单测，锁定 ``app/core/memory.py`` 的：
``record_vector_index`` / ``_sync_agent_memory_vector`` / ``_drop_agent_memory_vector`` /
``search_agent_memories`` / ``reindex_agent_memories``。

覆盖
----
- ``record_vector_index``：插入、按 ``chroma_id`` 幂等、``content_preview`` 截断 200、
  入参校验（类型 / chroma_id / collection_name）；
- 私有长期记忆**写**：Chroma 写入 + ``memory_vectors`` 落元数据 + 回写 ``vector_id``；
- Chroma 失败 **fail-soft**：记忆仍保存、``vector_id`` 保持 NULL、不抛异常；
- 私有长期记忆**改**：``content`` 变更触发重新索引；
- 私有长期记忆**删**：软删/硬删都清理 Chroma 并把 ``memory_vectors.is_deleted`` 置 1；
- ``search_agent_memories``：**必带** ``memory_type`` 过滤、跳过已删索引、
  拒绝 ``global_memory`` / 空类型 / 空查询，Chroma 异常**抛错不降级**；
- ``reindex_agent_memories``：只补缺失项，二次调用幂等；
- 共享长期记忆：``index_global_memory`` 写 ``user_{id}_global`` 且 ``agent_id`` 为 NULL、
  fail-soft；``search_global_memories`` 固定 ``memory_type=global_memory``、Chroma 异常抛错；
  ``reindex_global_memories`` 以 ``existing_vector_ids`` 核验后只补缺失项、幂等。

DB / 向量依赖说明
-----------------
SQLAlchemy + SQLite 内存库替身 ``memory.get_engine``；Chroma 用假件 monkeypatch
``app.services.vector_store``，**不连接真实 MySQL / ChromaDB**，也不做真实嵌入。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Optional

import pytest

AI_PYTHON_DIR = Path(__file__).resolve().parents[1]
if str(AI_PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(AI_PYTHON_DIR))

from app.core import memory  # noqa: E402
from app.schemas.common import ApiError, ErrorCode  # noqa: E402
from app.services import vector_store  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


_AGENT_DDL = (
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

#: 与 database/schema.sql 表 15 ``memory_vectors`` 对齐（仅含本模块用到的列）
_VECTOR_DDL = (
    "CREATE TABLE memory_vectors ("
    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "user_id INTEGER NOT NULL, "
    "memory_type TEXT NOT NULL, "
    "source_id INTEGER NOT NULL, "
    "agent_id INTEGER, "
    "chroma_id TEXT NOT NULL UNIQUE, "
    "collection_name TEXT NOT NULL, "
    "embedding_model TEXT NOT NULL, "
    "content_preview TEXT, "
    "source_version INTEGER NOT NULL DEFAULT 0, "
    "is_deleted INTEGER NOT NULL DEFAULT 0, "
    "created_at TEXT, "
    "updated_at TEXT)"
)


@pytest.fixture()
def engine(monkeypatch: pytest.MonkeyPatch):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    with eng.begin() as conn:
        conn.execute(text(_AGENT_DDL))
        conn.execute(text(_VECTOR_DDL))
    monkeypatch.setattr(memory, "get_engine", lambda: eng)
    yield eng
    eng.dispose()


class _StubVectorStore:
    """假 Chroma：记录调用参数，可注入失败与自定义检索结果。"""

    def __init__(self) -> None:
        self.upserts: list[dict[str, Any]] = []
        self.batch_upserts: list[dict[str, Any]] = []
        self.deletes: list[dict[str, Any]] = []
        self.queries: list[dict[str, Any]] = []
        self.existing_calls: list[dict[str, Any]] = []
        self.existing_ids: set[str] = set()
        self.fail_with: Optional[Exception] = None
        self.query_result: dict[str, Any] = {"ids": [[]], "documents": [[]], "distances": [[]]}

    def upsert_memory(self, **kwargs: Any) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.upserts.append(kwargs)

    def upsert_memories_batch(self, **kwargs: Any) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        items = list(kwargs.get("items") or [])
        self.batch_upserts.append({**kwargs, "items": items})

    def delete_vector(self, **kwargs: Any) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.deletes.append(kwargs)

    def query_similar(self, **kwargs: Any) -> dict[str, Any]:
        self.queries.append(kwargs)
        if self.fail_with is not None:
            raise self.fail_with
        return self.query_result


    def existing_vector_ids(self, **kwargs: Any) -> set[str]:
        self.existing_calls.append(kwargs)
        if self.fail_with is not None:
            raise self.fail_with
        return set(self.existing_ids)


@pytest.fixture()
def stub(monkeypatch: pytest.MonkeyPatch) -> _StubVectorStore:
    fake = _StubVectorStore()
    monkeypatch.setattr(vector_store, "upsert_memory", fake.upsert_memory)
    monkeypatch.setattr(vector_store, "upsert_memories_batch", fake.upsert_memories_batch)
    monkeypatch.setattr(vector_store, "delete_vector", fake.delete_vector)
    monkeypatch.setattr(vector_store, "query_similar", fake.query_similar)
    monkeypatch.setattr(vector_store, "existing_vector_ids", fake.existing_vector_ids)
    return fake


def _rows(engine, sql: str, params: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
    from sqlalchemy import text

    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(sql), params or {}).mappings().all()]


def _record(**overrides: Any) -> memory.AgentMemoryRecord:
    base: dict[str, Any] = {
        "user_id": 1,
        "agent_id": 10,
        "category": "experience",
        "content": "默认记忆内容",
    }
    base.update(overrides)
    return memory.AgentMemoryRecord(**base)


def _vector_rows(engine) -> list[dict[str, Any]]:
    return _rows(engine, "SELECT * FROM memory_vectors ORDER BY id")


# ---------------------------------------------------------------------------
# 一、record_vector_index
# ---------------------------------------------------------------------------


def test_chroma_id_convention() -> None:
    assert memory._agent_memory_chroma_id(42) == "agent_memory:42"


def test_record_vector_index_inserts(engine, stub: _StubVectorStore) -> None:
    row_id = _run(
        memory.record_vector_index(
            user_id=1,
            memory_type="agent_memory",
            source_id=7,
            chroma_id="agent_memory:7",
            collection_name="user_1_agent_10",
            embedding_model="qwen3.7-text-embedding-flash",
            agent_id=10,
            content_preview="一条记忆",
        )
    )
    assert row_id > 0
    rows = _vector_rows(engine)
    assert len(rows) == 1
    assert rows[0]["chroma_id"] == "agent_memory:7"
    assert rows[0]["source_id"] == 7
    assert rows[0]["memory_type"] == "agent_memory"
    assert rows[0]["collection_name"] == "user_1_agent_10"
    assert rows[0]["content_preview"] == "一条记忆"
    assert int(rows[0]["is_deleted"]) == 0


def test_record_vector_index_is_idempotent(engine, stub: _StubVectorStore) -> None:
    kwargs = {
        "user_id": 1,
        "memory_type": "agent_memory",
        "source_id": 7,
        "chroma_id": "agent_memory:7",
        "collection_name": "user_1_agent_10",
        "embedding_model": "m",
    }
    first = _run(memory.record_vector_index(**kwargs, content_preview="旧内容"))
    second = _run(memory.record_vector_index(**kwargs, content_preview="新内容"))

    assert first == second
    rows = _vector_rows(engine)
    assert len(rows) == 1
    assert rows[0]["content_preview"] == "新内容"


def test_record_vector_index_truncates_preview(engine, stub: _StubVectorStore) -> None:
    _run(
        memory.record_vector_index(
            user_id=1,
            memory_type="agent_memory",
            source_id=7,
            chroma_id="agent_memory:7",
            collection_name="user_1_agent_10",
            embedding_model="m",
            content_preview="字" * 300,
        )
    )
    assert len(_vector_rows(engine)[0]["content_preview"]) == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"memory_type": "bogus"},
        {"chroma_id": ""},
        {"collection_name": ""},
    ],
)
def test_record_vector_index_rejects_bad_input(
    engine, stub: _StubVectorStore, overrides: dict[str, Any]
) -> None:
    kwargs: dict[str, Any] = {
        "user_id": 1,
        "memory_type": "agent_memory",
        "source_id": 7,
        "chroma_id": "agent_memory:7",
        "collection_name": "user_1_agent_10",
        "embedding_model": "m",
    }
    kwargs.update(overrides)
    with pytest.raises(ApiError) as exc:
        _run(memory.record_vector_index(**kwargs))
    assert exc.value.code == ErrorCode.PARAM_INVALID


# ---------------------------------------------------------------------------
# 二、写 / 改 / 删 的向量同步
# ---------------------------------------------------------------------------


def test_write_syncs_vector_and_writes_back_vector_id(engine, stub: _StubVectorStore) -> None:
    memory_id = _run(memory.write_agent_memory(_record(content="用户偏好中文回复")))

    rows = _rows(engine, "SELECT * FROM agent_memories WHERE id = :id", {"id": memory_id})
    assert rows[0]["vector_id"] == f"agent_memory:{memory_id}"

    vectors = _vector_rows(engine)
    assert len(vectors) == 1
    assert vectors[0]["chroma_id"] == f"agent_memory:{memory_id}"
    assert vectors[0]["source_id"] == memory_id
    assert vectors[0]["memory_type"] == "agent_memory"

    assert len(stub.upserts) == 1
    call = stub.upserts[0]
    assert call["collection_name"] == "user_1_agent_10"
    assert call["vector_id"] == f"agent_memory:{memory_id}"
    assert call["document"] == "用户偏好中文回复"
    assert call["memory_type"] == "agent_memory"
    assert call["metadata"]["source_id"] == memory_id


def test_write_is_fail_soft_when_chroma_fails(engine, stub: _StubVectorStore) -> None:
    stub.fail_with = RuntimeError("chroma down")

    memory_id = _run(memory.write_agent_memory(_record(content="记忆仍应落库")))

    assert isinstance(memory_id, int) and memory_id > 0
    rows = _rows(engine, "SELECT * FROM agent_memories WHERE id = :id", {"id": memory_id})
    assert rows[0]["content"] == "记忆仍应落库"
    assert rows[0]["vector_id"] is None
    assert _vector_rows(engine) == []


def test_update_content_resyncs_vector(engine, stub: _StubVectorStore) -> None:
    memory_id = _run(memory.write_agent_memory(_record(content="旧内容")))
    updated = _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=memory_id,
            changes={"content": "新内容"},
            expected_version=1,
        )
    )

    assert updated["content"] == "新内容"
    assert len(stub.upserts) == 2
    assert stub.upserts[-1]["document"] == "新内容"
    assert _vector_rows(engine)[0]["content_preview"] == "新内容"


def test_update_without_content_does_not_resync(engine, stub: _StubVectorStore) -> None:
    memory_id = _run(memory.write_agent_memory(_record(content="内容")))
    _run(
        memory.update_agent_memory(
            user_id=1,
            agent_id=10,
            memory_id=memory_id,
            changes={"confidence": "high"},
            expected_version=1,
        )
    )
    assert len(stub.upserts) == 1


def test_soft_delete_marks_vector_deleted(engine, stub: _StubVectorStore) -> None:
    memory_id = _run(memory.write_agent_memory(_record(content="待删除")))
    _run(memory.delete_agent_memory(user_id=1, memory_id=memory_id))

    assert int(_vector_rows(engine)[0]["is_deleted"]) == 1
    assert len(stub.deletes) == 1
    assert stub.deletes[0]["vector_id"] == f"agent_memory:{memory_id}"

    row = _rows(engine, "SELECT is_deleted FROM agent_memories WHERE id = :id", {"id": memory_id})
    assert int(row[0]["is_deleted"]) == 1


def test_hard_delete_marks_vector_deleted(engine, stub: _StubVectorStore) -> None:
    memory_id = _run(memory.write_agent_memory(_record(content="物理删除")))
    _run(memory.delete_agent_memory(user_id=1, memory_id=memory_id, hard=True))

    assert _rows(engine, "SELECT * FROM agent_memories") == []
    assert int(_vector_rows(engine)[0]["is_deleted"]) == 1
    assert len(stub.deletes) == 1


def test_delete_is_fail_soft_when_chroma_fails(engine, stub: _StubVectorStore) -> None:
    memory_id = _run(memory.write_agent_memory(_record(content="删除时 Chroma 挂掉")))
    stub.fail_with = RuntimeError("chroma down")

    _run(memory.delete_agent_memory(user_id=1, memory_id=memory_id))

    row = _rows(engine, "SELECT is_deleted FROM agent_memories WHERE id = :id", {"id": memory_id})
    assert int(row[0]["is_deleted"]) == 1


# ---------------------------------------------------------------------------
# 三、search_agent_memories
# ---------------------------------------------------------------------------


def _seed_and_hit(engine, stub: _StubVectorStore, content: str = "检索目标") -> int:
    memory_id = _run(memory.write_agent_memory(_record(content=content)))
    chroma_id = f"agent_memory:{memory_id}"
    stub.query_result = {
        "ids": [[chroma_id]],
        "documents": [[content]],
        "distances": [[0.12]],
    }
    return memory_id


def test_search_passes_memory_type_filter(engine, stub: _StubVectorStore) -> None:
    memory_id = _seed_and_hit(engine, stub, "喜欢简洁回答")

    hits = _run(memory.search_agent_memories(1, 10, "回答风格", top_k=3))

    assert len(hits) == 1
    assert hits[0]["chroma_id"] == f"agent_memory:{memory_id}"
    assert hits[0]["memory_type"] == "agent_memory"
    assert hits[0]["content"] == "喜欢简洁回答"
    assert hits[0]["memory"]["id"] == memory_id
    assert hits[0]["distance"] == 0.12

    call = stub.queries[0]
    assert call["memory_types"] == ("agent_memory",)
    assert call["collection_name"] == "user_1_agent_10"
    assert call["n_results"] == 3


def test_search_respects_custom_memory_types(engine, stub: _StubVectorStore) -> None:
    _seed_and_hit(engine, stub)
    _run(
        memory.search_agent_memories(
            1, 10, "q", memory_types=("agent_memory", "conversation_summary")
        )
    )
    assert stub.queries[0]["memory_types"] == ("agent_memory", "conversation_summary")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": ""},
        {"query": "q", "top_k": 0},
        {"query": "q", "memory_types": ()},
        {"query": "q", "memory_types": ("bogus",)},
        {"query": "q", "memory_types": ("global_memory",)},
    ],
)
def test_search_rejects_bad_params(
    engine, stub: _StubVectorStore, kwargs: dict[str, Any]
) -> None:
    params: dict[str, Any] = {"query": "q"}
    params.update(kwargs)
    with pytest.raises(ApiError) as exc:
        _run(memory.search_agent_memories(1, 10, **params))
    assert exc.value.code == ErrorCode.PARAM_INVALID


def test_search_raises_when_chroma_unavailable(engine, stub: _StubVectorStore) -> None:
    _seed_and_hit(engine, stub)
    stub.fail_with = RuntimeError("chroma down")

    with pytest.raises(ApiError) as exc:
        _run(memory.search_agent_memories(1, 10, "q"))

    assert exc.value.code == ErrorCode.INTERNAL_ERROR
    assert "Chroma" in exc.value.message


def test_search_skips_soft_deleted_index(engine, stub: _StubVectorStore) -> None:
    memory_id = _seed_and_hit(engine, stub)
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text("UPDATE memory_vectors SET is_deleted = 1 WHERE chroma_id = :cid"),
            {"cid": f"agent_memory:{memory_id}"},
        )

    assert _run(memory.search_agent_memories(1, 10, "q")) == []


def test_search_skips_missing_memory_row(engine, stub: _StubVectorStore) -> None:
    memory_id = _seed_and_hit(engine, stub)
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM agent_memories WHERE id = :id"), {"id": memory_id}
        )

    assert _run(memory.search_agent_memories(1, 10, "q")) == []


# ---------------------------------------------------------------------------
# 四、reindex_agent_memories（补偿）
# ---------------------------------------------------------------------------


def test_reindex_indexes_only_pending(engine, stub: _StubVectorStore) -> None:
    stub.fail_with = RuntimeError("chroma down")
    for index in range(2):
        _run(memory.write_agent_memory(_record(content=f"待补建-{index}")))
    assert _vector_rows(engine) == []

    stub.fail_with = None
    result = _run(memory.reindex_agent_memories(1, 10))

    assert result["indexed"] == 2
    assert result["skipped"] == 0
    assert result["collection_name"] == "user_1_agent_10"
    assert len(_vector_rows(engine)) == 2
    assert len(stub.batch_upserts) == 1

    again = _run(memory.reindex_agent_memories(1, 10))
    assert again["indexed"] == 0
    assert again["skipped"] == 2


def test_reindex_with_no_memories_returns_zero(engine, stub: _StubVectorStore) -> None:
    result = _run(memory.reindex_agent_memories(1, 10))
    assert result == {"indexed": 0, "skipped": 0, "collection_name": "user_1_agent_10"}
    assert stub.batch_upserts == []


# ---------------------------------------------------------------------------
# 五、共享长期记忆（global_memories）—— 写入 / 检索 / 补偿
# ---------------------------------------------------------------------------


def _seed_global_index(
    engine, *, memory_id: int, content: str = "共享内容", is_deleted: int = 0
) -> str:
    from sqlalchemy import text

    chroma_id = f"global_memory:{memory_id}"
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO memory_vectors (user_id, memory_type, source_id, agent_id, "
                "chroma_id, collection_name, embedding_model, content_preview, is_deleted) "
                "VALUES (1, 'global_memory', :source_id, NULL, :chroma_id, "
                "'user_1_global', 'm', :preview, :is_deleted)"
            ),
            {
                "source_id": memory_id,
                "chroma_id": chroma_id,
                "preview": content[:200],
                "is_deleted": is_deleted,
            },
        )
    return chroma_id


def test_global_memory_chroma_id_convention() -> None:
    assert memory._global_memory_chroma_id(9) == "global_memory:9"


def test_index_global_memory_syncs_chroma_and_metadata(
    engine, stub: _StubVectorStore
) -> None:
    _run(
        memory.index_global_memory(
            user_id=1, memory_id=9, content="用户偏好深色主题", category="preference"
        )
    )

    assert len(stub.upserts) == 1
    call = stub.upserts[0]
    assert call["collection_name"] == "user_1_global"
    assert call["vector_id"] == "global_memory:9"
    assert call["memory_type"] == "global_memory"
    assert call["document"] == "用户偏好深色主题"
    assert call["metadata"] == {"user_id": 1, "source_id": 9, "category": "preference"}

    vectors = _vector_rows(engine)
    assert len(vectors) == 1
    assert vectors[0]["memory_type"] == "global_memory"
    assert vectors[0]["source_id"] == 9
    assert vectors[0]["agent_id"] is None
    assert vectors[0]["collection_name"] == "user_1_global"
    assert vectors[0]["chroma_id"] == "global_memory:9"


def test_index_global_memory_is_fail_soft(engine, stub: _StubVectorStore) -> None:
    stub.fail_with = RuntimeError("chroma down")

    _run(memory.index_global_memory(user_id=1, memory_id=9, content="记忆已由 Java 落库"))

    assert stub.upserts == []


def test_index_global_memory_omits_category_when_absent(
    engine, stub: _StubVectorStore
) -> None:
    _run(memory.index_global_memory(user_id=1, memory_id=9, content="无分类"))

    assert stub.upserts[0]["metadata"] == {"user_id": 1, "source_id": 9}


def test_search_global_memories_returns_hits(
    engine, stub: _StubVectorStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    chroma_id = _seed_global_index(engine, memory_id=9, content="用户偏好深色主题")
    stub.query_result = {
        "ids": [[chroma_id]],
        "documents": [["用户偏好深色主题"]],
        "distances": [[0.2]],
    }

    async def _resolve(user_id: int, memory_ids):
        assert user_id == 1
        assert memory_ids == [9]
        return {
            9: {
                "memory_id": 9,
                "category": "preference",
                "content": "用户偏好深色主题",
                "version": 2,
                "valid_until": None,
            }
        }

    monkeypatch.setattr(memory, "_resolve_global_memories_authority", _resolve)

    hits = _run(memory.search_global_memories(1, "主题偏好", top_k=3))

    assert len(hits) == 1
    assert hits[0]["chroma_id"] == chroma_id
    assert hits[0]["memory_type"] == "global_memory"
    assert hits[0]["source_id"] == 9
    assert hits[0]["agent_id"] is None
    assert hits[0]["collection_name"] == "user_1_global"
    assert hits[0]["content"] == "用户偏好深色主题"
    assert hits[0]["distance"] == 0.2
    assert hits[0]["memory"] is None
    assert hits[0]["memory_version"] == 2
    assert hits[0]["authority"] == "java"

    call = stub.queries[0]
    assert call["collection_name"] == "user_1_global"
    assert call["memory_types"] == ("global_memory",)
    assert call["n_results"] == 3


@pytest.mark.parametrize(
    "kwargs",
    [
        {"query": ""},
        {"query": "   "},
        {"query": "q", "top_k": 0},
        {"query": "q", "top_k": -1},
    ],
)
def test_search_global_memories_rejects_bad_params(
    engine, stub: _StubVectorStore, kwargs: dict[str, Any]
) -> None:
    with pytest.raises(ApiError) as exc:
        _run(memory.search_global_memories(1, **kwargs))
    assert exc.value.code == ErrorCode.PARAM_INVALID


def test_search_global_memories_raises_when_chroma_unavailable(
    engine, stub: _StubVectorStore
) -> None:
    stub.fail_with = RuntimeError("chroma down")

    with pytest.raises(ApiError) as exc:
        _run(memory.search_global_memories(1, "q"))

    assert exc.value.code == ErrorCode.INTERNAL_ERROR
    assert "Chroma" in exc.value.message


def test_search_global_memories_skips_soft_deleted(
    engine, stub: _StubVectorStore
) -> None:
    chroma_id = _seed_global_index(engine, memory_id=9, is_deleted=1)
    stub.query_result = {
        "ids": [[chroma_id]],
        "documents": [["x"]],
        "distances": [[0.1]],
    }

    assert _run(memory.search_global_memories(1, "q")) == []


def test_search_global_memories_skips_unknown_source(
    engine, stub: _StubVectorStore
) -> None:
    stub.query_result = {
        "ids": [["global_memory:404"]],
        "documents": [["x"]],
        "distances": [[0.1]],
    }

    assert _run(memory.search_global_memories(1, "q")) == []


def test_reindex_global_memories_backfills_missing_vectors(
    engine, stub: _StubVectorStore
) -> None:
    chroma_id = _seed_global_index(engine, memory_id=9, content="旧内容")
    stub.existing_ids = set()

    result = _run(memory.reindex_global_memories(1))

    assert result == {
        "indexed": 1,
        "skipped": 0,
        "collection_name": "user_1_global",
        "degraded": True,
    }
    assert stub.existing_calls[0]["collection_name"] == "user_1_global"
    assert stub.existing_calls[0]["vector_ids"] == [chroma_id]
    assert len(stub.batch_upserts) == 1
    assert stub.batch_upserts[0]["items"] == [(chroma_id, "旧内容", "global_memory")]
    assert stub.batch_upserts[0]["metadata"] == [{"user_id": 1, "source_id": 9}]
    assert len(_vector_rows(engine)) == 1

    stub.existing_ids = {chroma_id}
    again = _run(memory.reindex_global_memories(1))

    assert again == {
        "indexed": 0,
        "skipped": 1,
        "collection_name": "user_1_global",
        "degraded": True,
    }
    assert len(stub.batch_upserts) == 1


def test_reindex_global_memories_ignores_soft_deleted_rows(
    engine, stub: _StubVectorStore
) -> None:
    _seed_global_index(engine, memory_id=9, is_deleted=1)
    stub.existing_ids = set()

    result = _run(memory.reindex_global_memories(1))

    assert result["indexed"] == 0
    assert result["skipped"] == 0
    assert stub.batch_upserts == []
    assert stub.existing_calls[0]["vector_ids"] == []


def test_reindex_global_memories_without_registry_returns_zero(
    engine, stub: _StubVectorStore
) -> None:
    result = _run(memory.reindex_global_memories(1))

    assert result == {
        "indexed": 0,
        "skipped": 0,
        "collection_name": "user_1_global",
        "degraded": True,
    }
    assert stub.batch_upserts == []


def test_reindex_global_memories_with_items_uses_full_content(
    engine, stub: _StubVectorStore
) -> None:
    result = _run(
        memory.reindex_global_memories(
            1,
            items=[
                {"memory_id": 11, "content": "全量内容", "category": "habit"},
                {"id": 12, "content": "   "},
                {"id": 0, "content": "无 id"},
                {"id": "bad", "content": "非法 id"},
            ],
        )
    )

    assert result == {
        "indexed": 1,
        "skipped": 0,
        "collection_name": "user_1_global",
        "degraded": False,
    }
    assert stub.existing_calls[0]["collection_name"] == "user_1_global"
    assert stub.existing_calls[0]["vector_ids"] == ["global_memory:11"]
    assert stub.batch_upserts[0]["items"] == [
        ("global_memory:11", "全量内容", "global_memory")
    ]
    assert stub.batch_upserts[0]["metadata"] == [
        {"user_id": 1, "source_id": 11, "category": "habit"}
    ]
    rows = _vector_rows(engine)
    assert [(r["chroma_id"], r["source_id"]) for r in rows] == [("global_memory:11", 11)]


def test_reindex_global_memories_items_skips_existing_vectors(
    engine, stub: _StubVectorStore
) -> None:
    stub.existing_ids = {"global_memory:12"}
    items = [
        {"memory_id": 11, "content": "新增内容"},
        {"memory_id": 12, "content": "已存在内容"},
    ]

    result = _run(memory.reindex_global_memories(1, items=items))

    assert result == {
        "indexed": 1,
        "skipped": 1,
        "collection_name": "user_1_global",
        "degraded": False,
    }
    assert stub.existing_calls[0]["collection_name"] == "user_1_global"
    assert stub.existing_calls[0]["vector_ids"] == [
        "global_memory:11",
        "global_memory:12",
    ]
    assert stub.batch_upserts[0]["items"] == [
        ("global_memory:11", "新增内容", "global_memory")
    ]
    assert [r["chroma_id"] for r in _vector_rows(engine)] == ["global_memory:11"]


def test_reindex_global_memories_items_is_idempotent(
    engine, stub: _StubVectorStore
) -> None:
    items = [
        {"memory_id": 21, "content": "内容 A", "category": "preference"},
        {"memory_id": 22, "content": "内容 B"},
    ]

    first = _run(memory.reindex_global_memories(1, items=items))
    assert first == {
        "indexed": 2,
        "skipped": 0,
        "collection_name": "user_1_global",
        "degraded": False,
    }
    assert len(stub.batch_upserts) == 1

    stub.existing_ids = {"global_memory:21", "global_memory:22"}
    second = _run(memory.reindex_global_memories(1, items=items))

    assert second == {
        "indexed": 0,
        "skipped": 2,
        "collection_name": "user_1_global",
        "degraded": False,
    }
    assert len(stub.batch_upserts) == 1
    assert len(_vector_rows(engine)) == 2


def test_reindex_global_memories_with_empty_items_returns_zero(
    engine, stub: _StubVectorStore
) -> None:
    result = _run(memory.reindex_global_memories(1, items=[]))

    assert result == {
        "indexed": 0,
        "skipped": 0,
        "collection_name": "user_1_global",
        "degraded": False,
    }
    assert stub.existing_calls[0]["vector_ids"] == []
    assert stub.batch_upserts == []
    assert _vector_rows(engine) == []


def test_reindex_global_memories_raises_when_chroma_unavailable(
    engine, stub: _StubVectorStore
) -> None:
    stub.fail_with = RuntimeError("chroma down")

    with pytest.raises(RuntimeError):
        _run(
            memory.reindex_global_memories(
                1, items=[{"memory_id": 31, "content": "上游挂掉时不得降级"}]
            )
        )
    assert _vector_rows(engine) == []