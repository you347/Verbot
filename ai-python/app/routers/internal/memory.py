"""Verbot Java -> Python 内部接口：记忆检索/向量同步/重建索引域（自 internal.py 拆分，2026-12-21）。"""

from __future__ import annotations

import hmac
import ipaddress
import logging
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.core import learning, orchestrator, recovery
from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, InternalResponse
from app.schemas.internal import (
    MEMORY_REINDEX_MAX_ITEMS,
    AgentStartRequest,
    CommMessageRequest,
    DayMindChangesRequest,
    DeadReplayRequest,
    DecomposeTaskRequest,
    LearningDecayRequest,
    MemoryReindexRequest,
    MemorySearchRequest,
    MandateRevokedRequest,
    McpTestRequest,
    RecoveryRehangRequest,
    SupervisorTaskRequest,
    TaskClarifyRequest,
    TaskExecuteRequest,
    TaskFeedbackRequest,
    TaskInputRequest,
    TaskPermissionRequest,
    TaskPlanDecisionRequest,
    TaskSteerRequest,
    TeamPlanRequest,
    TeamRunRequest,
)

logger = logging.getLogger(__name__)

from app.routers.internal.common import logger, router, task_router  # noqa: F401


# ---------------------------------------------------------------------------
# 记忆语义检索（P3 / T38）
# ---------------------------------------------------------------------------


@router.post(
    "/memories/search",
    response_model=InternalResponse,
    summary="语义检索记忆（ChromaDB + 百炼嵌入）",
)
async def search_memories(payload: MemorySearchRequest) -> InternalResponse:
    """按自然语言查询做**语义检索**，供 Java 对外代理（P3 验收第 4 条）。

    - ``scope=global``：用户共享 collection（``global_memory``）；
    - ``scope=agent``：指定 Agent 的私有 collection（``agent_memory``），``agent_id`` 必填；
    - Chroma/嵌入不可用时**抛错**，绝不降级为关键词匹配。
    """
    from app.core import memory

    text = (payload.query or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "语义检索需要非空查询文本", http_status=400)
    if not 1 <= payload.top_k <= 20:
        raise ApiError(ErrorCode.PARAM_INVALID, "top_k 必须在 1-20 之间", http_status=400)

    if payload.scope == "agent":
        if payload.agent_id is None:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                "scope=agent 时必须提供 agent_id",
                http_status=400,
            )
        hits = await memory.search_agent_memories(
            user_id=payload.user_id,
            agent_id=payload.agent_id,
            query=text,
            top_k=payload.top_k,
        )
    else:
        hits = await memory.search_global_memories(
            user_id=payload.user_id,
            query=text,
            top_k=payload.top_k,
        )

    logger.info(
        "语义检索完成：user_id=%s scope=%s agent_id=%s top_k=%s hits=%d",
        payload.user_id,
        payload.scope,
        payload.agent_id,
        payload.top_k,
        len(hits),
    )
    items = [
        {
            "memory_id": int(hit.get("source_id") or 0),
            "memory_type": hit.get("memory_type"),
            "agent_id": hit.get("agent_id"),
            "content": hit.get("content") or "",
            "distance": hit.get("distance"),
        }
        for hit in hits
    ]
    return InternalResponse(data={"items": items})


# ---------------------------------------------------------------------------
# 共享记忆向量同步（CLC-R1 / R1-A，01 §4.3）
# ---------------------------------------------------------------------------

#: 单条同步正文上限（契约冻结：超限拒绝，不截断冒充完整）。
MEMORY_VECTOR_SYNC_MAX_CONTENT = 2000


class MemoryVectorSyncRequest(BaseModel):
    """Java 向量同步 worker 的请求体（python-internal.yaml#MemoryVectorSyncRequest）。"""

    model_config = ConfigDict(extra="ignore")

    user_id: int = Field(ge=1)
    memory_id: int = Field(ge=1)
    action: Literal["upsert", "delete"]
    content_version: int = Field(ge=1)
    content: Optional[str] = None
    category: Optional[str] = None
    dedupe_key: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _validate_content_by_action(self) -> "MemoryVectorSyncRequest":
        if self.action == "upsert":
            if self.content is None or not self.content.strip():
                raise ValueError("upsert 必须带非空 content")
            if len(self.content) > MEMORY_VECTOR_SYNC_MAX_CONTENT:
                raise ValueError(
                    f"content 超过 {MEMORY_VECTOR_SYNC_MAX_CONTENT} 字符，拒绝同步"
                )
        elif self.content not in (None, ""):
            raise ValueError("delete 不允许携带 content")
        return self


@router.post(
    "/memories/global/vector-sync",
    response_model=InternalResponse,
    summary="共享记忆向量同步（upsert/delete，CLC-R1 / R1-A）",
)
async def sync_global_memory_vector(payload: MemoryVectorSyncRequest) -> InternalResponse:
    """把共享记忆的当前状态同步到 ChromaDB 与 ``memory_vectors``。

    - 以 ``memory_vectors.source_version`` 做单调校验：入参版本更低返回 stale；
    - upsert 写 metadata ``memory_type/user_id/source_id/source_version``；
    - delete 删除 Chroma 向量并软标记 ``memory_vectors.is_deleted=1``；
    - 同版本重复调用幂等；所有失败显式抛出（500），不静默成功。
    """
    from app.core import memory

    result = await memory.sync_global_memory_vector(
        user_id=payload.user_id,
        memory_id=payload.memory_id,
        action=payload.action,
        content_version=payload.content_version,
        content=payload.content,
        category=payload.category,
    )
    logger.info(
        "共享记忆向量同步完成：user_id=%s memory_id=%s action=%s version=%s applied=%s stale=%s",
        payload.user_id,
        payload.memory_id,
        payload.action,
        payload.content_version,
        result.get("applied"),
        result.get("reason") == "stale",
    )
    return InternalResponse(data=result)


# ---------------------------------------------------------------------------
# 共享长期记忆重建索引（P3 / W3-C）
# ---------------------------------------------------------------------------


@router.post(
    "/memories/reindex",
    response_model=InternalResponse,
    summary="重建共享长期记忆向量索引（幂等）",
)
async def reindex_memories(payload: MemoryReindexRequest) -> InternalResponse:
    """按 Java 下发的**全文**补建共享长期记忆向量（历史数据重建入口）。

    - 只处理 Java 已落库的 ``global_memories.id``（Python 不直连该表，ADR §5 铁律 1）；
    - 参数非法（空 items / 超 100 条 / 非法项）一律 400，不做静默截断；
    - Chroma / 嵌入不可用时按 500 上报，**不降级为关键词**、**不伪造 indexed**；
    - 幂等由 ``memory.reindex_global_memories`` 的 ``existing_vector_ids`` 过滤保证：
      已存在的 ``chroma_id`` 计入 ``skipped``，重复调用 ``indexed=0``。
    """
    from app.core import memory

    if not payload.items:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"items 不能为空（1-{MEMORY_REINDEX_MAX_ITEMS} 条）",
            http_status=400,
        )
    if len(payload.items) > MEMORY_REINDEX_MAX_ITEMS:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"items 最多 {MEMORY_REINDEX_MAX_ITEMS} 条",
            http_status=400,
        )

    items: list[dict[str, object]] = []
    for index, item in enumerate(payload.items):
        content = (item.content or "").strip()
        if item.memory_id <= 0 or not content:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"items[{index}] 非法：memory_id 必须大于 0 且 content 不能为空",
                http_status=400,
            )
        items.append(
            {"memory_id": item.memory_id, "content": content, "category": item.category}
        )

    try:
        result = await memory.reindex_global_memories(payload.user_id, items=items)
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - 重建失败必须显式上报，禁止降级
        logger.error(
            "共享长期记忆重建索引失败（Chroma 不可用）：user_id=%s type=%s",
            payload.user_id,
            type(exc).__name__,
        )
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"向量重建不可用（Chroma）：{type(exc).__name__}",
            http_status=500,
        ) from exc

    logger.info(
        "共享长期记忆重建索引完成：user_id=%s indexed=%s skipped=%s degraded=%s",
        payload.user_id,
        result.get("indexed"),
        result.get("skipped"),
        result.get("degraded"),
    )
    return InternalResponse(
        data={
            "indexed": int(result.get("indexed") or 0),
            "skipped": int(result.get("skipped") or 0),
            "collection_name": result.get("collection_name"),
            "degraded": bool(result.get("degraded")),
        }
    )
