"""本文件用途
------------
统一嵌入入口：把文本批量转成向量（P3 / T29，模型见 D-P3-16）。

依据契约
--------
- ``doc/电子规划/p3/P3落地设计.md`` §3.3（选型实测）与 L1-P3-5（配置口径已冻结）
- ``ai-python/app/core/config.py``（已存在）：``bailian_embedding_enabled`` /
  ``_model`` / ``_dim`` / ``_batch``
- ``doc/架构决策记录.md`` §2（向量化走百炼云端）、§五（配置只从环境变量读）

主要责任模块
------------
services 层；只被 ``app/services/vector_store.py`` 调用，调用方不直接碰 SDK。

实现状态
--------
真实实现（OpenAI 兼容端点）。

**为什么每次都校验返回维度**：``qwen3.7-text-embedding-flash`` 只支持 1024 / 512 两档，
请求 2048 / 1536 时它会**静默返回 1024 且不报错**（2026-10-24 实测）。若不校验，
错误维度的向量会被写进索引，直到检索效果变差才被发现。
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

#: 单次请求的文本条数上限（实测：本模型 25，text-embedding-v3/v4 只有 10）
BATCH_SIZE_DEFAULT = 25

_client: Any = None


def embedding_config_snapshot() -> dict[str, Any]:
    """导出嵌入配置快照（不含密钥），用于日志与自检。"""
    return {
        "enabled": settings.bailian_embedding_enabled,
        "model": settings.bailian_embedding_model,
        "dim": settings.bailian_embedding_dim,
        "batch": _batch_size(),
    }


def _batch_size() -> int:
    size = int(settings.bailian_embedding_batch or BATCH_SIZE_DEFAULT)
    return size if size > 0 else BATCH_SIZE_DEFAULT


def get_embedding_client():
    """获取 OpenAI 兼容客户端（惰性创建，进程内复用）。"""
    global _client
    if _client is None:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
            logger.error("openai SDK 未安装，无法调用嵌入服务")
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
        _client = OpenAI(
            api_key=settings.require_dashscope_key(),
            base_url=settings.resolved_dashscope_base_url,
            timeout=30,
            max_retries=2,
        )
    return _client


def reset_embedding_client() -> None:
    """清空客户端缓存（配置变更或测试用）。"""
    global _client
    _client = None


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    """把一批文本转成向量，返回顺序与入参一致。

    Args:
        texts: 待向量化的文本；不允许空串（调用前应已过滤）。

    Raises:
        ApiError: 未开启嵌入、缺密钥、入参为空，或返回维度与配置不符。
    """
    if not texts:
        return []
    if not settings.bailian_embedding_enabled:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "记忆向量化未开启（BAILIAN_EMBEDDING_ENABLED=false）",
            http_status=500,
        )

    cleaned: list[str] = []
    for index, raw in enumerate(texts):
        text = (raw or "").strip()
        if not text:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"第 {index + 1} 条待向量化文本为空",
                http_status=400,
            )
        cleaned.append(text)

    vectors: list[list[float]] = []
    for start in range(0, len(cleaned), _batch_size()):
        vectors.extend(_embed_batch(cleaned[start : start + _batch_size()]))
    return vectors


def embed_one(text: str) -> list[float]:
    """单条文本向量化（内部复用批量入口，保证两条路径行为一致）。"""
    return embed_texts([text])[0]


def _embed_batch(batch: list[str]) -> list[list[float]]:
    client = get_embedding_client()
    try:
        response = client.embeddings.create(
            model=settings.bailian_embedding_model,
            input=batch,
            dimensions=settings.bailian_embedding_dim,
        )
    except ApiError:
        raise
    except Exception as exc:
        logger.error("嵌入调用失败：%s", exc)
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "记忆向量化失败，请稍后重试",
            http_status=500,
        ) from exc

    vectors = [list(item.embedding) for item in response.data]
    if len(vectors) != len(batch):
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"嵌入返回条数不符：请求 {len(batch)} 条，返回 {len(vectors)} 条",
            http_status=500,
        )
    expected = int(settings.bailian_embedding_dim)
    for index, vector in enumerate(vectors):
        if len(vector) != expected:
            raise ApiError(
                ErrorCode.INTERNAL_ERROR,
                f"嵌入维度不符：期望 {expected}，实际 {len(vector)}（第 {index + 1} 条）",
                http_status=500,
            )
    return vectors


def describe_error(exc: Optional[BaseException]) -> str:
    """把异常压成一行可读文本（日志与回调失败原因共用）。"""
    if exc is None:
        return ""
    return f"{type(exc).__name__}: {exc}"[:300]


__all__ = [
    "BATCH_SIZE_DEFAULT",
    "describe_error",
    "embed_one",
    "embed_texts",
    "embedding_config_snapshot",
    "get_embedding_client",
    "reset_embedding_client",
]