"""本文件用途
------------
ChromaDB 向量库封装（本地持久化目录，非独立服务）。

依据契约
--------
- ``doc/架构决策记录.md`` §2 技术栈（D12：ChromaDB 本地目录，非独立服务）、
  §2（向量化走百炼云端）、``doc/安全沙箱设计.md`` §五（配置只从环境变量读）
- ``ai-python/app/core/config.py``（已存在，禁止改写）：
  ``settings.chroma_path``（本地持久化目录）+ ``settings.bailian_embedding_*``
- ``doc/电子规划/p3/P3落地设计.md`` §3.2（collection 命名与 ``memory_type`` 过滤，D-P3-11/12）
- ``database/schema.sql`` 表 15 ``memory_vectors``：
  ``chroma_id`` / ``collection_name``（``user_{user_id}_global`` / ``user_{user_id}_agent_{agent_id}``）
- ``doc/架构决策记录.md`` §5（边界铁律 1）/§6（数据归属）：Python 仅对 ``agent_memories`` / ``memory_vectors``
  两张表有直连读写权限；向量本体存 ChromaDB，MySQL 侧只存索引元数据。

主要责任模块
------------
services 层；由 ``app/core/memory.py``（P3 记忆系统）调用。

实现状态
--------
P3 / T29：客户端、collection 命名、写入、检索、删除均为**真实实现**。

两个刻意的设计选择：

1. **永不把 ``query_texts`` / 裸 ``documents`` 交给 Chroma**——那会触发 Chroma 内置的
   ONNX 默认模型下载。所有向量都由 ``services/embedding.py`` 显式算好再传入，
   ``embedding_model`` 才可能与 ``memory_vectors`` 里记录的一致。
2. **检索必须显式声明 ``memory_types``**——同一 collection 里混着事实型记忆与对话摘要，
   漏写过滤会让摘要污染事实召回（P3落地设计 §3.2 硬约束）。
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.services.embedding import embed_one, embed_texts, embedding_config_snapshot

logger = logging.getLogger(__name__)

#: collection 命名前缀（与 schema.sql 中 collection_name 注释保持一致，D-P3-11）
GLOBAL_COLLECTION_PREFIX = "user_{user_id}_global"
AGENT_COLLECTION_PREFIX = "user_{user_id}_agent_{agent_id}"

#: 记忆类型（写进 Chroma 的 metadata，检索时必带）
MEMORY_TYPE_GLOBAL = "global_memory"
MEMORY_TYPE_AGENT = "agent_memory"
MEMORY_TYPE_SUMMARY = "conversation_summary"

#: 跨类型召回（既要事实也要摘要）时显式传入
ALL_MEMORY_TYPES = (MEMORY_TYPE_GLOBAL, MEMORY_TYPE_AGENT, MEMORY_TYPE_SUMMARY)


def vector_store_config_snapshot() -> dict[str, Any]:
    """导出向量库配置快照（不含密钥），用于日志与自检。"""
    return {
        "persist_dir": str(settings.chroma_path),
        "embedding": embedding_config_snapshot(),
    }


def global_collection_name(user_id: int) -> str:
    """全局记忆（共享 + 长期）collection 名，如 ``user_1_global``。"""
    return f"user_{user_id}_global"


def agent_collection_name(user_id: int, agent_id: int) -> str:
    """Agent 私有记忆 collection 名，如 ``user_1_agent_2``。"""
    return f"user_{user_id}_agent_{agent_id}"


_client: Any = None


def get_chroma_client():
    """获取进程内 ChromaDB 持久化客户端（惰性创建、按需导入）。"""
    global _client
    if _client is None:
        try:
            import chromadb
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
            logger.error("ChromaDB 未安装，无法使用向量库（请检查 conda 环境 verbot）")
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
        _client = chromadb.PersistentClient(path=str(settings.chroma_path))
    return _client


def reset_chroma_client() -> None:
    """清空客户端缓存（配置变更或测试用）。"""
    global _client
    _client = None


def get_or_create_collection(name: str, *, embedding_function: Any = None):
    """获取或创建 collection。

    不传 ``embedding_function`` 时 Chroma 会退化成内置 ONNX 模型——本项目的向量
    一律由 ``services/embedding.py`` 显式生成，因此默认保持 None 并只传 ``embeddings``。

    Args:
        name: collection 名（见 ``global_collection_name`` / ``agent_collection_name``）。
        embedding_function: 仅在明确要换 provider 时传入。
    """
    client = get_chroma_client()
    return client.get_or_create_collection(name=name, embedding_function=embedding_function)


def memory_type_filter(
    memory_types: Sequence[str],
    *,
    extra: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """构造 Chroma ``where`` 条件：至少限定 ``memory_type``，可叠加额外条件。

    Raises:
        ApiError: ``memory_types`` 为空——这是硬约束，不允许"不带类型"的检索。
    """
    if not memory_types:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "检索必须显式指定 memory_types，避免对话摘要污染事实召回",
            http_status=400,
        )
    type_condition: dict[str, Any] = (
        {"memory_type": memory_types[0]}
        if len(memory_types) == 1
        else {"memory_type": {"$in": list(memory_types)}}
    )
    if not extra:
        return type_condition
    return {"$and": [type_condition, dict(extra)]}


def upsert_memory(
    *,
    collection_name: str,
    vector_id: str,
    document: str,
    memory_type: str,
    metadata: Optional[dict[str, Any]] = None,
    embedding: Optional[Sequence[float]] = None,
) -> None:
    """写入/更新一条向量。

    向量本体存 ChromaDB；对应 ``memory_vectors`` 行由 ``app/core/memory.py`` 维护。

    Args:
        memory_type: ``global_memory`` / ``agent_memory`` / ``conversation_summary``，
            会写进 metadata 供检索过滤——漏传会让这条记录"搜不到也删不掉"。
        embedding: 已算好的向量；不传则用统一嵌入入口现算一次。
    """
    if not memory_type:
        raise ApiError(ErrorCode.PARAM_INVALID, "写入向量必须提供 memory_type", http_status=400)

    vector = list(embedding) if embedding is not None else embed_one(document)
    payload = dict(metadata or {})
    payload["memory_type"] = memory_type
    payload["embedding_model"] = settings.bailian_embedding_model

    collection = get_or_create_collection(collection_name)
    collection.upsert(
        ids=[vector_id],
        documents=[document],
        metadatas=[payload],
        embeddings=[vector],
    )


def upsert_memories_batch(
    *,
    collection_name: str,
    items: Sequence[tuple[str, str, str]],
    metadata: Optional[Sequence[dict[str, Any]]] = None,
) -> None:
    """批量写入 ``(vector_id, document, memory_type)``，向量一次批量算完。

    补偿任务重灌时按批量走，调用次数只有逐条写的 1/N（批量上限见
    ``settings.bailian_embedding_batch``）。
    """
    if not items:
        return
    names = [name for _, _, name in items]
    if any(not name for name in names):
        raise ApiError(ErrorCode.PARAM_INVALID, "批量写入必须逐条提供 memory_type", http_status=400)

    vectors = embed_texts([document for _, document, _ in items])
    payloads: list[dict[str, Any]] = []
    for index, (_, _, memory_type) in enumerate(items):
        payload = dict(metadata[index]) if metadata else {}
        payload["memory_type"] = memory_type
        payload["embedding_model"] = settings.bailian_embedding_model
        payloads.append(payload)

    collection = get_or_create_collection(collection_name)
    collection.upsert(
        ids=[vector_id for vector_id, _, _ in items],
        documents=[document for _, document, _ in items],
        metadatas=payloads,
        embeddings=vectors,
    )


def query_similar(
    *,
    collection_name: str,
    memory_types: Sequence[str],
    query_text: Optional[str] = None,
    query_embedding: Optional[Sequence[float]] = None,
    n_results: int = 5,
    extra_where: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """相似度检索。

    ``query_text`` 与 ``query_embedding`` 至少提供一个；**必须**显式给出
    ``memory_types``（见 ``memory_type_filter`` 的说明）。
    """
    if query_text is None and query_embedding is None:
        raise ApiError(ErrorCode.PARAM_INVALID, "相似度检索需要 query_text 或 query_embedding", http_status=400)

    where = memory_type_filter(memory_types, extra=extra_where)
    vector = list(query_embedding) if query_embedding is not None else embed_one(query_text or "")

    collection = get_or_create_collection(collection_name)
    return collection.query(
        query_embeddings=[vector],
        n_results=n_results,
        where=where,
    )


def delete_vector(*, collection_name: str, vector_id: str) -> None:
    """按 vector_id 删除向量（软删除语义由 MySQL 侧 ``is_deleted`` 承载）。"""
    collection = get_or_create_collection(collection_name)
    collection.delete(ids=[vector_id])


def existing_vector_ids(
    *, collection_name: str, vector_ids: Sequence[str]
) -> set[str]:
    """返回 ``vector_ids`` 中**确实存在于 Chroma** 的那部分（补偿任务据此只补缺失项）。

    ``memory_vectors`` 只记元数据，无法证明向量本体没丢；补偿前用它做一次核验，
    才不会把「其实还在」的向量反复重灌。
    """
    if not vector_ids:
        return set()
    collection = get_or_create_collection(collection_name)
    payload = collection.get(ids=list(vector_ids), include=[])
    return {str(item) for item in (payload.get("ids") or [])}


def delete_vectors(*, collection_name: str, vector_ids: Sequence[str]) -> None:
    """批量删除向量（漂移清理任务用）。"""
    if not vector_ids:
        return
    collection = get_or_create_collection(collection_name)
    collection.delete(ids=list(vector_ids))


__all__ = [
    "AGENT_COLLECTION_PREFIX",
    "ALL_MEMORY_TYPES",
    "GLOBAL_COLLECTION_PREFIX",
    "MEMORY_TYPE_AGENT",
    "MEMORY_TYPE_GLOBAL",
    "MEMORY_TYPE_SUMMARY",
    "agent_collection_name",
    "delete_vector",
    "delete_vectors",
    "existing_vector_ids",
    "get_chroma_client",
    "get_or_create_collection",
    "global_collection_name",
    "memory_type_filter",
    "query_similar",
    "reset_chroma_client",
    "upsert_memories_batch",
    "upsert_memory",
    "vector_store_config_snapshot",
]