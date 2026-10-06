"""本文件用途
------------
Agent 运行时状态存储与实时推送：写 Redis 供 Java 读取，同时经 WebSocket 直推前端。

依据契约
--------
- ``doc/架构决策记录.md``
  - §3 服务拓扑：``Python --WebSocket--> Vue`` 实时链路**不绕 Java**（§5 边界铁律 2）
  - §7 命名规范（D5）：Redis 键 ``snake_case`` + 冒号分层，示例 ``agent:status:{user_id}:{agent_id}``
  - §5/§6 边界与数据归属：Java 直连 Redis 读取 Agent 状态（ADR D2 / R3），TTL 约 30 秒
- ``contracts/ws/events.md`` §5.1：``agent_status`` 事件字段（agent_id/agent_name/status/task_id/message）
- ``database/schema.sql`` 表 4 ``agent_configs.status``：
  ``idle/running/waiting_input/error/done``（实时状态以 Redis 为准）

主要责任模块
------------
core 层；由 ``app/core/orchestrator.py`` 与 ``app/routers/ws.py`` 协同使用。

写入方 / 读取方
---------------
Python 写、Java 读（doc/架构决策记录.md §5 边界铁律 / §6 数据归属）。Python 对 ``agent_configs`` 表只读，
本模块不写任何 MySQL 业务表。
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.schemas.ws_events import AgentStatus, build_agent_status, utc_now_iso8601_ms

logger = logging.getLogger(__name__)

#: Redis 键模板 —— doc/架构决策记录.md §7 命名规范（D5，示例键即 agent:status:{user_id}:{agent_id}）
AGENT_STATUS_KEY_TEMPLATE = "agent:status:{user_id}:{agent_id}"

#: Redis 中 Agent 心跳 TTL（秒）—— contracts/ws/events.md §6 说明「TTL 约 30 秒」
AGENT_STATUS_TTL_SECONDS = 30


@dataclass
class AgentStatusSnapshot:
    """Agent 实时状态快照（Python 写 Redis 的值结构）。"""

    agent_id: int
    agent_name: str
    status: AgentStatus
    task_id: Optional[int] = None
    message: str = ""
    updated_at: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


def agent_status_key(user_id: int, agent_id: int) -> str:
    """构造 Redis 状态键，如 ``agent:status:1:2``。"""
    return AGENT_STATUS_KEY_TEMPLATE.format(user_id=user_id, agent_id=agent_id)


_redis_client: Any = None


def get_redis():
    """获取进程内 Redis 异步客户端（惰性创建、按需导入）。"""
    global _redis_client
    if _redis_client is None:
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
            logger.error("redis 客户端未安装，无法写入 Agent 实时状态")
            raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
        _redis_client = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            decode_responses=True,
        )
    return _redis_client


async def close_redis() -> None:
    """关闭 Redis 客户端（应用关闭时调用）。"""
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


async def set_agent_status(
    *,
    user_id: int,
    agent_id: int,
    agent_name: str,
    status: AgentStatus,
    task_id: Optional[int] = None,
    message: str = "",
    publish: bool = True,
) -> AgentStatusSnapshot:
    """写入 Agent 实时状态并（可选）经 WebSocket 推送。

    步骤：
      1. 以 ``agent:status:{user_id}:{agent_id}`` 为键写 JSON，TTL 30 秒（Java 直连读取）；
      2. 构造 ``agent_status`` 事件直推该用户的 WebSocket 连接（不绕 Java）。

    TODO(P1)：与 Java 核对 Redis 值的确切结构（JSON 字符串 vs Hash 字段名）；
              ADR D2/R3 只约定「Java 直连 Redis 读取」，未逐字给出值结构。
    """
    snapshot = AgentStatusSnapshot(
        agent_id=agent_id,
        agent_name=agent_name,
        status=status,
        task_id=task_id,
        message=message,
        updated_at=utc_now_iso8601_ms(),
    )
    redis = get_redis()
    await redis.set(agent_status_key(user_id, agent_id), snapshot.to_json(), ex=AGENT_STATUS_TTL_SECONDS)

    if publish:
        # 局部导入：连接管理器归属 routers/ws.py，避免 core 与 routers 在导入期互相耦合
        from app.routers.ws import get_connection_manager

        event = build_agent_status(
            agent_id=agent_id,
            agent_name=agent_name,
            status=status,
            task_id=task_id,
            message=message,
        )
        sent = await get_connection_manager().send_to_user(user_id, event)
        logger.debug("已推送 agent_status：user_id=%s agent_id=%s 连接数=%d", user_id, agent_id, sent)
    return snapshot


async def get_agent_status(user_id: int, agent_id: int) -> Optional[dict[str, Any]]:
    """读取 Agent 实时状态（Redis 中不存在或已过期时返回 None）。"""
    redis = get_redis()
    raw = await redis.get(agent_status_key(user_id, agent_id))
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        logger.warning("Redis 中 agent 状态值无法解析：key=%s", agent_status_key(user_id, agent_id))
        return None


async def clear_agent_status(user_id: int, agent_id: int) -> None:
    """清除 Agent 实时状态（Agent 停止/关闭时调用）。"""
    redis = get_redis()
    await redis.delete(agent_status_key(user_id, agent_id))


__all__ = [
    "AGENT_STATUS_KEY_TEMPLATE",
    "AGENT_STATUS_TTL_SECONDS",
    "AgentStatusSnapshot",
    "agent_status_key",
    "clear_agent_status",
    "close_redis",
    "get_agent_status",
    "get_redis",
    "set_agent_status",
]