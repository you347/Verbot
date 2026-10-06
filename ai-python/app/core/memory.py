"""本文件用途
------------
记忆系统（四象限：共享/私有 × 长期/短期）的读写入口。

依据契约
--------
- ``doc/架构决策记录.md``
  - §5 边界铁律 1：业务表只有 Java 能写；Python **仅**对 ``agent_memories``、``memory_vectors``
    两张表有直连读写权限；``agent_configs`` 只读
  - §6 数据归属：表 14 ``agent_memories``（私有 + 长期）、表 15 ``memory_vectors``（向量索引元数据）
- ``doc/安全沙箱设计.md``
  - §3.4 SQL 全部参数化、最小权限；§六 所有查询必须带 ``user_id`` 条件做多用户隔离
- ``database/schema.sql``：
  - ``agent_memories``：``user_id`` / ``agent_id`` / ``category`` / ``content`` / ``source`` /
    ``vector_id`` / ``expiry_type`` / ``is_deleted``
  - ``memory_vectors``：``user_id`` / ``memory_type`` / ``source_id`` / ``agent_id`` /
    ``chroma_id`` / ``collection_name`` / ``embedding_model`` / ``content_preview`` / ``is_deleted``
- ``contracts/openapi/java-api.yaml``：``POST /api/v1/callback/memories`` → 写 ``global_memories``

主要责任模块
------------
core 层；由 ``app/core/orchestrator.py`` 在对话/任务结束后调用，
向量读写委托 ``app/services/vector_store.py``，全局记忆落库走 ``app/services/java_callback.py``。

写入权限矩阵（硬约束）
----------------------
| 记忆类型 | 存储位置 | Python 权限 |
|---|---|---|
| 私有长期（agent_memories） | MySQL 直连 | 读 + 写 |
| 向量索引（memory_vectors） | MySQL 直连 | 读 + 写 |
| 共享长期（global_memories） | 仅 Java 可写 | 经 ``/api/v1/callback/memories`` 回调 |
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import NotImplementedYetError

logger = logging.getLogger(__name__)

#: 记忆分类（agent_memories.category）—— database/schema.sql 表 14
AGENT_MEMORY_CATEGORIES: tuple[str, ...] = (
    "task_preference",
    "experience",
    "user_interaction_pattern",
)

#: 记忆类型（memory_vectors.memory_type）—— database/schema.sql 表 15
MEMORY_VECTOR_TYPES: tuple[str, ...] = (
    "global_memory",
    "agent_memory",
    "conversation_summary",
)

#: 过期策略（agent_memories.expiry_type）
AGENT_MEMORY_EXPIRY_TYPES: tuple[str, ...] = ("permanent", "temporary")


@dataclass
class AgentMemoryRecord:
    """私有长期记忆记录（agent_memories）。"""

    user_id: int
    agent_id: int
    category: str
    content: str
    source: str = "ai_auto"
    vector_id: Optional[str] = None
    expiry_type: str = "permanent"


_engine: Any = None


def get_engine():
    """获取 SQLAlchemy 引擎（惰性创建、按需导入）。

    连接串来自 ``settings.mysql_url``（密钥不落盘、不入库、不打印）。
    """
    global _engine
    if _engine is None:
        try:
            from sqlalchemy import create_engine
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
            logger.error("SQLAlchemy 未安装，无法访问记忆表")
            raise NotImplementedYetError("TODO(P3)：SQLAlchemy 未安装，记忆直连不可用") from exc
        _engine = create_engine(settings.mysql_url, pool_pre_ping=True, future=True)
    return _engine


def dispose_engine() -> None:
    """释放连接池（应用关闭时调用）。"""
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


async def write_agent_memory(record: AgentMemoryRecord) -> int:
    """写入一条私有长期记忆，返回 ``agent_memories.id``。

    TODO(P3)：
      1. 使用 SQLAlchemy 参数化 INSERT（禁止字符串拼接，doc/安全沙箱设计.md §3.4）；
      2. 写入后调用 ``app/services/vector_store.py`` 生成向量，
         并在 ``memory_vectors`` 回填 ``vector_id`` / ``chroma_id``。
    """
    raise NotImplementedYetError("TODO(P3)：私有长期记忆写入尚未实现")


async def list_agent_memories(
    *,
    user_id: int,
    agent_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """列出一个 Agent 的私有长期记忆。

    所有查询必须带 ``user_id`` 条件做多用户隔离（doc/安全沙箱设计.md §六）。
    """
    raise NotImplementedYetError("TODO(P3)：私有长期记忆查询尚未实现")


async def delete_agent_memory(*, user_id: int, memory_id: int, hard: bool = False) -> None:
    """删除私有长期记忆（默认软删除：``is_deleted=1``）。"""
    raise NotImplementedYetError("TODO(P3)：私有长期记忆删除尚未实现")


async def record_vector_index(
    *,
    user_id: int,
    memory_type: str,
    source_id: int,
    chroma_id: str,
    collection_name: str,
    embedding_model: str,
    agent_id: Optional[int] = None,
    content_preview: Optional[str] = None,
) -> int:
    """在 ``memory_vectors`` 写入向量索引元数据，返回其主键 id。"""
    raise NotImplementedYetError("TODO(P3)：向量索引元数据写入尚未实现")


async def extract_memories(
    *,
    user_id: int,
    agent_id: int,
    conversation: list[dict[str, Any]],
) -> list[AgentMemoryRecord]:
    """从对话中提取记忆。

    TODO(P3)：用 LLM 抽取；共享长期记忆经 ``/api/v1/callback/memories`` 回调 Java 落库，
              私有长期记忆直连写入 ``agent_memories``。
    """
    raise NotImplementedYetError("TODO(P3)：记忆提取尚未实现")


__all__ = [
    "AGENT_MEMORY_CATEGORIES",
    "AGENT_MEMORY_EXPIRY_TYPES",
    "MEMORY_VECTOR_TYPES",
    "AgentMemoryRecord",
    "delete_agent_memory",
    "dispose_engine",
    "extract_memories",
    "get_engine",
    "list_agent_memories",
    "record_vector_index",
    "write_agent_memory",
]