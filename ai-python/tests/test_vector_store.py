"""向量库封装单测：类型过滤、显式嵌入、批量写入、检索参数。

为什么这些值得锁：

1. **``memory_type`` 过滤是硬约束**：同一 collection 里混着事实型记忆与对话摘要，
   漏写过滤会让摘要污染事实召回——"能搜但搜错"是最难发现的故障（P3落地设计 §3.2）。
2. **不能把 ``query_texts`` 交给 Chroma**：那会触发 Chroma 内置 ONNX 模型下载，
   与 ``memory_vectors.embedding_model`` 记录的模型不是同一个。
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.services import vector_store


class _StubCollection:
    """只记录调用参数，不碰真实 Chroma。"""

    def __init__(self) -> None:
        self.upsert_kwargs: dict | None = None
        self.query_kwargs: dict | None = None
        self.delete_kwargs: dict | None = None

    def upsert(self, **kwargs) -> None:
        self.upsert_kwargs = kwargs

    def query(self, **kwargs) -> dict:
        self.query_kwargs = kwargs
        return {"ids": [[]], "documents": [[]], "distances": [[]]}

    def delete(self, **kwargs) -> None:
        self.delete_kwargs = kwargs


@pytest.fixture()
def stub_collection(monkeypatch):
    collection = _StubCollection()
    monkeypatch.setattr(vector_store, "get_or_create_collection", lambda name, **_: collection)
    monkeypatch.setattr(settings, "bailian_embedding_model", "stub-embedding")
    return collection


# ---------------------------------------------------------------------------
# memory_type_filter
# ---------------------------------------------------------------------------


def test_filter_single_type():
    where = vector_store.memory_type_filter([vector_store.MEMORY_TYPE_AGENT])
    assert where == {"memory_type": "agent_memory"}


def test_filter_multi_type_uses_in():
    where = vector_store.memory_type_filter(
        [vector_store.MEMORY_TYPE_GLOBAL, vector_store.MEMORY_TYPE_SUMMARY]
    )
    assert where == {"memory_type": {"$in": ["global_memory", "conversation_summary"]}}


def test_filter_with_extra_builds_and():
    where = vector_store.memory_type_filter(["agent_memory"], extra={"user_id": 1})
    assert where == {"$and": [{"memory_type": "agent_memory"}, {"user_id": 1}]}


def test_filter_requires_memory_types():
    with pytest.raises(ApiError) as excinfo:
        vector_store.memory_type_filter([])
    assert excinfo.value.code == ErrorCode.PARAM_INVALID


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------


def test_upsert_memory_embeds_when_missing(stub_collection, monkeypatch):
    monkeypatch.setattr(vector_store, "embed_one", lambda text: [0.5] * 4)
    vector_store.upsert_memory(
        collection_name="user_1_agent_2",
        vector_id="vec-1",
        document="用户偏好先解释再执行",
        memory_type=vector_store.MEMORY_TYPE_AGENT,
        metadata={"agent_id": 2},
    )
    kwargs = stub_collection.upsert_kwargs
    assert kwargs["ids"] == ["vec-1"]
    assert kwargs["embeddings"] == [[0.5] * 4]
    assert kwargs["metadatas"][0]["memory_type"] == "agent_memory"
    assert kwargs["metadatas"][0]["embedding_model"] == "stub-embedding"
    assert kwargs["metadatas"][0]["agent_id"] == 2


def test_upsert_memory_skips_embedding_when_given(stub_collection, monkeypatch):
    def _boom(text):  # pragma: no cover - 被调用即失败
        raise AssertionError("已有向量时不应再调用嵌入")

    monkeypatch.setattr(vector_store, "embed_one", _boom)
    vector_store.upsert_memory(
        collection_name="user_1_global",
        vector_id="vec-2",
        document="文档",
        memory_type=vector_store.MEMORY_TYPE_GLOBAL,
        embedding=[0.1, 0.2],
    )
    assert stub_collection.upsert_kwargs["embeddings"] == [[0.1, 0.2]]


def test_upsert_memory_requires_memory_type(stub_collection):
    with pytest.raises(ApiError) as excinfo:
        vector_store.upsert_memory(
            collection_name="user_1_global",
            vector_id="vec-3",
            document="文档",
            memory_type="",
        )
    assert excinfo.value.code == ErrorCode.PARAM_INVALID
    assert stub_collection.upsert_kwargs is None


def test_upsert_memories_batch_embeds_once(stub_collection, monkeypatch):
    seen: list[list[str]] = []

    def _fake_embed_texts(texts):
        seen.append(list(texts))
        return [[float(i)] * 3 for i, _ in enumerate(texts)]

    monkeypatch.setattr(vector_store, "embed_texts", _fake_embed_texts)
    vector_store.upsert_memories_batch(
        collection_name="user_1_agent_2",
        items=[
            ("a", "记忆一", "agent_memory"),
            ("b", "记忆二", "agent_memory"),
            ("c", "摘要", "conversation_summary"),
        ],
    )
    assert len(seen) == 1 and len(seen[0]) == 3
    kwargs = stub_collection.upsert_kwargs
    assert kwargs["ids"] == ["a", "b", "c"]
    assert [meta["memory_type"] for meta in kwargs["metadatas"]] == [
        "agent_memory",
        "agent_memory",
        "conversation_summary",
    ]


# ---------------------------------------------------------------------------
# 检索
# ---------------------------------------------------------------------------


def test_query_similar_uses_query_embeddings_never_texts(stub_collection, monkeypatch):
    monkeypatch.setattr(vector_store, "embed_one", lambda text: [0.25] * 4)
    vector_store.query_similar(
        collection_name="user_1_global",
        memory_types=[vector_store.MEMORY_TYPE_GLOBAL],
        query_text="部署为什么失败",
        n_results=3,
    )
    kwargs = stub_collection.query_kwargs
    assert kwargs["query_embeddings"] == [[0.25] * 4]
    assert "query_texts" not in kwargs
    assert kwargs["where"] == {"memory_type": "global_memory"}
    assert kwargs["n_results"] == 3


def test_query_similar_passes_extra_where(stub_collection):
    vector_store.query_similar(
        collection_name="user_1_agent_2",
        memory_types=["agent_memory"],
        query_embedding=[0.1, 0.2],
        extra_where={"agent_id": 2},
    )
    assert stub_collection.query_kwargs["where"] == {
        "$and": [{"memory_type": "agent_memory"}, {"agent_id": 2}]
    }


def test_query_similar_requires_memory_types(monkeypatch):
    def _boom(name, **_):  # pragma: no cover - 被调用即失败
        raise AssertionError("参数校验失败时不应触碰 collection")

    monkeypatch.setattr(vector_store, "get_or_create_collection", _boom)
    with pytest.raises(ApiError) as excinfo:
        vector_store.query_similar(
            collection_name="user_1_global",
            memory_types=[],
            query_embedding=[0.1],
        )
    assert excinfo.value.code == ErrorCode.PARAM_INVALID


def test_query_similar_requires_text_or_embedding(stub_collection):
    with pytest.raises(ApiError) as excinfo:
        vector_store.query_similar(
            collection_name="user_1_global",
            memory_types=["global_memory"],
        )
    assert excinfo.value.code == ErrorCode.PARAM_INVALID
    assert stub_collection.query_kwargs is None


# ---------------------------------------------------------------------------
# 删除与配置
# ---------------------------------------------------------------------------


def test_delete_vectors_skips_empty(stub_collection):
    vector_store.delete_vectors(collection_name="user_1_global", vector_ids=[])
    assert stub_collection.delete_kwargs is None


def test_delete_vectors_passes_ids(stub_collection):
    vector_store.delete_vectors(collection_name="user_1_global", vector_ids=["a", "b"])
    assert stub_collection.delete_kwargs == {"ids": ["a", "b"]}


def test_collection_naming():
    assert vector_store.global_collection_name(1) == "user_1_global"
    assert vector_store.agent_collection_name(1, 2) == "user_1_agent_2"


def test_config_snapshot_has_no_secret(monkeypatch):
    monkeypatch.setattr(settings, "bailian_embedding_enabled", True)
    snapshot = vector_store.vector_store_config_snapshot()
    assert snapshot["embedding"]["enabled"] is True
    assert "key" not in str(snapshot).lower()