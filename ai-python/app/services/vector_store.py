"""本文件用途
------------
ChromaDB 向量库封装（本地持久化目录，非独立服务）。

依据契约
--------
- ``doc/架构决策记录.md`` §2 技术栈（D12：ChromaDB 本地目录，非独立服务）、
  §2（向量化默认本地方案，可切百炼）、``doc/安全沙箱设计.md`` §五（配置只从环境变量读）
- ``ai-python/app/core/config.py``（已存在，禁止改写）：
  ``settings.chroma_path``（本地持久化目录）+ ``settings.bailian_embedding_enabled`` / ``_model``
- ``database/schema.sql`` 表 15 ``memory_vectors``：
  ``chroma_id`` / ``collection_name``（示例 ``user_{user_id}_global``）/ ``embedding_model`` 等元数据
- ``doc/架构决策记录.md`` §5（边界铁律 1）/§6（数据归属）：Python 仅对 ``agent_memories`` / ``memory_vectors``
  两张表有直连读写权限；向量本体存 ChromaDB，MySQL 侧只存索引元数据。

主要责任模块
------------
services 层；由 ``app/core/memory.py``（P3 记忆系统）调用。

实现状态
--------
客户端创建 / collection 命名 / 增删查能力为**真实实现**（惰性导入 chromadb）。
TODO(P3)：嵌入模型方案（本地方案 vs 百炼 ``BAILIAN_EMBEDDING_ENABLED``）与中文检索质量的选型、
          以及 PG/Chroma 侧记忆的写入时机与去重策略，在 P3 记忆系统阶段落地。
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError

logger = logging.getLogger(__name__)

#: collection 命名前缀（与 schema.sql 中 collection_name 示例保持一致）
GLOBAL_COLLECTION_PREFIX = "user_{user_id}_global"
AGENT_COLLECTION_PREFIX = "user_{user_id}_agent_{agent_id}"


def vector_store_config_snapshot() -> dict[str, Any]:
    """导出向量库配置快照（不含密钥），用于日志与自检。"""
    return {
        "persist_dir": str(settings.chroma_path),
        "bailian_embedding_enabled": settings.bailian_embedding_enabled,
        "bailian_embedding_model": settings.bailian_embedding_model,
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


def get_or_create_collection(name: str, *, embedding_function: Any = None):
    """获取或创建 collection。

    Args:
        name: collection 名（见 ``global_collection_name`` / ``agent_collection_name``）。
        embedding_function: 自定义嵌入函数；不传则使用 Chroma 默认。

    TODO(P3)：确定使用本地嵌入还是百炼 ``BAILIAN_EMBEDDING_MODEL``，
              并保证与 ``memory_vectors.embedding_model`` 记录一致。
    """
    client = get_chroma_client()
    return client.get_or_create_collection(name=name, embedding_function=embedding_function)


def upsert_memory(
    *,
    collection_name: str,
    vector_id: str,
    document: str,
    metadata: Optional[dict[str, Any]] = None,
    embedding: Optional[Sequence[float]] = None,
) -> None:
    """写入/更新一条向量。

    向量本体存 ChromaDB；对应 ``memory_vectors`` 行由 ``app/core/memory.py`` 维护（P3）。

    TODO(P3)：当 ``embedding`` 为空且未配置嵌入函数时，应调用统一嵌入入口生成向量，
              避免每次调用隐式下载默认模型。
    """
    collection = get_or_create_collection(collection_name)
    collection.upsert(
        ids=[vector_id],
        documents=[document],
        metadatas=[metadata or {}],
        embeddings=[list(embedding)] if embedding is not None else None,
    )


def query_similar(
    *,
    collection_name: str,
    query_text: Optional[str] = None,
    query_embedding: Optional[Sequence[float]] = None,
    n_results: int = 5,
    where: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """相似度检索。``query_text`` 与 ``query_embedding`` 至少提供一个。"""
    if query_text is None and query_embedding is None:
        raise NotImplementedYetError("TODO(P3)：相似度检索需要 query_text 或 query_embedding")
    collection = get_or_create_collection(collection_name)
    kwargs: dict[str, Any] = {"n_results": n_results}
    if where:
        kwargs["where"] = where
    if query_embedding is not None:
        kwargs["query_embeddings"] = [list(query_embedding)]
    else:
        kwargs["query_texts"] = [query_text]
    return collection.query(**kwargs)


def delete_vector(*, collection_name: str, vector_id: str) -> None:
    """按 vector_id 删除向量（软删除语义由 MySQL 侧 ``is_deleted`` 承载）。"""
    collection = get_or_create_collection(collection_name)
    collection.delete(ids=[vector_id])


__all__ = [
    "AGENT_COLLECTION_PREFIX",
    "GLOBAL_COLLECTION_PREFIX",
    "agent_collection_name",
    "delete_vector",
    "get_chroma_client",
    "get_or_create_collection",
    "global_collection_name",
    "query_similar",
    "upsert_memory",
    "vector_store_config_snapshot",
]