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
import os
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Optional, Sequence, TypeVar

from filelock import FileLock, Timeout as FileLockTimeout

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

# ---------------------------------------------------------------------------
# 多进程并发治理（2026-12-21）
# ---------------------------------------------------------------------------
# Chroma PersistentClient 不支持多进程同时打开同一个持久化目录：服务进程持有一个
# 客户端时，另一个进程（CLI/烟测/运维脚本）写入后，服务端检索可能抛出 ``InternalError``。
# 这里用「进程内 RLock + 跨进程文件锁」串行化 Chroma 访问，并在瞬态错误时重建客户端
# 重试；跨进程互斥锁文件放在 Chroma 持久化目录内（同一目录共用同一把锁）。

_TypeVarT = TypeVar("_TypeVarT")

_PROCESS_LOCK = threading.RLock()
_FILE_LOCKS: dict[str, FileLock] = {}
_FILE_LOCKS_GUARD = threading.Lock()
_LOCK_FILE_NAME = ".chroma-access.lock"
_LOCK_TIMEOUT_SECONDS = float(os.getenv("VERBOT_CHROMA_LOCK_TIMEOUT_SECONDS", "30"))
_RETRY_ATTEMPTS = max(1, int(os.getenv("VERBOT_CHROMA_RETRY_ATTEMPTS", "3")))
_RETRY_BACKOFF_SECONDS = float(os.getenv("VERBOT_CHROMA_RETRY_BACKOFF_SECONDS", "0.2"))


def _file_lock_for(path_str: str) -> FileLock:
    """按持久化目录取跨进程文件锁单例（线程间共享；同线程可重入）。"""
    resolved = str((settings.chroma_path if not path_str else path_str))
    with _FILE_LOCKS_GUARD:
        lock = _FILE_LOCKS.get(resolved)
        if lock is None:
            base = settings.chroma_path
            base.mkdir(parents=True, exist_ok=True)
            lock = FileLock(
                str(base / _LOCK_FILE_NAME),
                timeout=_LOCK_TIMEOUT_SECONDS,
                thread_local=False,
            )
            _FILE_LOCKS[resolved] = lock
        return lock


@contextmanager
def chroma_guard():
    """串行化当前进程与其它进程对 Chroma 持久化目录的访问。

    使用顺序固定为 进程内 RLock → 跨进程 FileLock，避免锁顺序反转死锁；
    FileLockTimeout 转成 ApiError，让调用方得到统一的可诊断错误。
    """
    with _PROCESS_LOCK:
        lock = _file_lock_for("")
        try:
            with lock:
                yield
        except FileLockTimeout as exc:  # pragma: no cover - 极端争抢场景
            logger.error("获取 Chroma 跨进程锁超时：timeout=%ss", _LOCK_TIMEOUT_SECONDS)
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                "向量库繁忙，请稍后重试",
                http_status=503,
            ) from exc


def _call_with_chroma_retry(operation: Callable[[], _TypeVarT]) -> _TypeVarT:
    """在跨进程锁内执行 Chroma 操作；瞬态失败时重置客户端并重试。"""
    last_exc: Optional[BaseException] = None
    for attempt in range(1, _RETRY_ATTEMPTS + 1):
        try:
            with chroma_guard():
                return operation()
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - Chroma 内部错误形态不稳定，统一重试
            last_exc = exc
            logger.warning(
                "Chroma 访问失败（attempt=%d/%d）：%s",
                attempt,
                _RETRY_ATTEMPTS,
                type(exc).__name__,
            )
            if attempt < _RETRY_ATTEMPTS:
                reset_chroma_client()
                time.sleep(_RETRY_BACKOFF_SECONDS * attempt)
    assert last_exc is not None
    raise last_exc


def get_chroma_client():
    """获取进程内 ChromaDB 持久化客户端（惰性创建、按需导入）。"""
    global _client
    if _client is None:
        try:
            import chromadb
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
            logger.error("ChromaDB 未安装，无法使用向量库（请检查 conda 环境 verbot）")
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
        with chroma_guard():
            if _client is None:
                _client = chromadb.PersistentClient(path=str(settings.chroma_path))
    return _client


def reset_chroma_client() -> None:
    """清空客户端缓存（配置变更、跨进程写入后重试或测试用）。"""
    global _client
    _client = None


def _get_collection_direct(name: str, *, embedding_function: Any = None):
    """在已持有锁（或调用方自行负责加锁）时获取 collection。"""
    client = get_chroma_client()
    return client.get_or_create_collection(name=name, embedding_function=embedding_function)


def get_or_create_collection(name: str, *, embedding_function: Any = None):
    """获取或创建 collection（带跨进程锁与瞬态重试）。

    不传 ``embedding_function`` 时 Chroma 会退化成内置 ONNX 模型——本项目的向量
    一律由 ``services/embedding.py`` 显式生成，因此默认保持 None 并只传 ``embeddings``。

    Args:
        name: collection 名（见 ``global_collection_name`` / ``agent_collection_name``）。
        embedding_function: 仅在明确要换 provider 时传入。
    """
    # 仅保证「打开目录/获取 collection」在跨进程锁内完成；失败重试由读写操作外层统一负责
    with chroma_guard():
        return _get_collection_direct(name, embedding_function=embedding_function)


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

    def _write() -> None:
        collection = get_or_create_collection(collection_name)
        collection.upsert(
            ids=[vector_id],
            documents=[document],
            metadatas=[payload],
            embeddings=[vector],
        )

    _call_with_chroma_retry(_write)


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

    def _write_batch() -> None:
        collection = get_or_create_collection(collection_name)
        collection.upsert(
            ids=[vector_id for vector_id, _, _ in items],
            documents=[document for _, document, _ in items],
            metadatas=payloads,
            embeddings=vectors,
        )

    _call_with_chroma_retry(_write_batch)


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

    def _query() -> dict[str, Any]:
        collection = get_or_create_collection(collection_name)
        return collection.query(
            query_embeddings=[vector],
            n_results=n_results,
            where=where,
        )

    return _call_with_chroma_retry(_query)


def delete_vector(*, collection_name: str, vector_id: str) -> None:
    """按 vector_id 删除向量（软删除语义由 MySQL 侧 ``is_deleted`` 承载）。"""

    def _delete() -> None:
        collection = get_or_create_collection(collection_name)
        collection.delete(ids=[vector_id])

    _call_with_chroma_retry(_delete)


def existing_vector_ids(
    *, collection_name: str, vector_ids: Sequence[str]
) -> set[str]:
    """返回 ``vector_ids`` 中**确实存在于 Chroma** 的那部分（补偿任务据此只补缺失项）。

    ``memory_vectors`` 只记元数据，无法证明向量本体没丢；补偿前用它做一次核验，
    才不会把「其实还在」的向量反复重灌。
    """
    if not vector_ids:
        return set()

    def _get() -> set[str]:
        collection = get_or_create_collection(collection_name)
        payload = collection.get(ids=list(vector_ids), include=[])
        return {str(item) for item in (payload.get("ids") or [])}

    return _call_with_chroma_retry(_get)


def delete_vectors(*, collection_name: str, vector_ids: Sequence[str]) -> None:
    """批量删除向量（漂移清理任务用）。"""
    if not vector_ids:
        return

    def _delete_many() -> None:
        collection = get_or_create_collection(collection_name)
        collection.delete(ids=list(vector_ids))

    _call_with_chroma_retry(_delete_many)


__all__ = [
    "AGENT_COLLECTION_PREFIX",
    "ALL_MEMORY_TYPES",
    "GLOBAL_COLLECTION_PREFIX",
    "MEMORY_TYPE_AGENT",
    "MEMORY_TYPE_GLOBAL",
    "MEMORY_TYPE_SUMMARY",
    "agent_collection_name",
    "chroma_guard",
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