"""本文件用途
------------
Agent 运行时状态存储与实时推送：写 Redis 供 Java 读取，同时经 WebSocket 直推前端。

同时承载**私有短期记忆**（四象限之「私有 + 短期」，第 3 象限）：
Redis 键 ``session:agent:{user_id}:{agent_id}``（**List**，**TTL 30 分钟**，ADR D43）。

依据契约
--------
- ``doc/架构决策记录.md``
  - §3 服务拓扑：``Python --WebSocket--> Vue`` 实时链路**不绕 Java**（§5 边界铁律 2）
  - §7 命名规范（D5）：Redis 键 ``snake_case`` + 冒号分层，示例 ``agent:status:{user_id}:{agent_id}``
  - §5/§6 边界与数据归属：Java 直连 Redis 读取 Agent 状态（ADR D2 / R3）
  - §6 数据归属 / **D33**（P1-P2 只做 2 象限）/ **D43**：私有短期记忆键
    ``session:agent:{user_id}:{agent_id}``，类型 **List**，TTL **30 分钟**
- ``doc/电子规划/p1/P1落地设计.md`` §6.2：``agent:status:{user_id}:{agent_id}`` 为 **Hash**，
  字段 ``status/task_id/message/agent_name/updated_at``，**TTL「无（随心跳刷新）」**；
  30 秒 TTL 属另一个键 ``agent:heartbeat:{agent_id}``（String，本模块不涉及）。
- ``contracts/ws/events.md`` §5.1：``agent_status`` 事件字段（agent_id/agent_name/status/task_id/message）
- ``database/schema.sql`` 表 4 ``agent_configs.status``：
  ``idle/running/waiting_input/error/done``（实时状态以 Redis 为准）

主要责任模块
------------
core 层；由 ``app/core/orchestrator.py`` 与 ``app/routers/ws.py`` 协同使用；
私有短期记忆由 ``app/core/memory.py``（长期记忆）配对的会话链路使用。

写入方 / 读取方
---------------
Python 写、Java 读（doc/架构决策记录.md §5 边界铁律 / §6 数据归属）。Python 对 ``agent_configs`` 表只读，
本模块不写任何 MySQL 业务表。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.schemas.ws_events import AgentStatus, build_agent_status, utc_now_iso8601_ms

logger = logging.getLogger(__name__)

#: Redis 键模板 —— doc/架构决策记录.md §7 命名规范（D5，示例键即 agent:status:{user_id}:{agent_id}）
AGENT_STATUS_KEY_TEMPLATE = "agent:status:{user_id}:{agent_id}"

#: 私有短期记忆 Redis 键模板 —— ADR §6 / D43（List）
AGENT_SHORT_TERM_KEY_TEMPLATE = "session:agent:{user_id}:{agent_id}"

#: 私有短期记忆 TTL（秒）—— ADR §6 / D43 定案：**30 分钟**
AGENT_SHORT_TERM_TTL_SECONDS = 30 * 60

#: 单个 Agent 私有短期记忆保留的最大条数（超出丢弃最旧项，避免 List 无界增长）
AGENT_SHORT_TERM_MAX_ITEMS = 50


@dataclass
class AgentStatusSnapshot:
    """Agent 实时状态快照（Python 写 Redis 的值结构）。"""

    agent_id: int
    agent_name: str
    status: AgentStatus
    task_id: Optional[int] = None
    message: str = ""
    updated_at: str = ""

    def to_redis_hash(self) -> dict[str, str]:
        """转换为 Redis Hash 字段映射（§6.2 定案结构，值一律为字符串）。

        - 字段固定为 ``status/task_id/message/agent_name/updated_at``，全部 snake_case；
        - ``task_id`` 是数字，写入前统一 ``str``；为 ``None``（idle）时写空串，
          与 Java ``AgentServiceImpl`` 的 ``parseLong``（空串 → null）兼容；
        - ``agent_id`` 不进 Hash（Java 由请求入参补齐，§6.2 字段集不含它）。
        """
        return {
            "status": str(self.status),
            "task_id": "" if self.task_id is None else str(self.task_id),
            "message": self.message,
            "agent_name": self.agent_name,
            "updated_at": self.updated_at,
        }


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
            # 本机 Redis server 为 5.0（RESP2-only），而 redis-py 新版默认走 RESP3
            # （连接即发 HELLO 3，被 5.0 拒绝）；显式回落 RESP2 以兼容既有服务端。
            # 若日后服务端升级到 ≥6，可删除本参数恢复 RESP3。
            protocol=2,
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
      1. 以 ``agent:status:{user_id}:{agent_id}`` 为键写 **Hash**（§6.2 字段集、
         无 TTL），使 Java ``AgentServiceImpl`` 的 ``opsForHash().entries()`` 可读；
      2. 构造 ``agent_status`` 事件直推该用户的 WebSocket 连接（不绕 Java）。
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
    # Hash 写入（§6.2）：不设 TTL（随心跳刷新）；30s TTL 属另一个键 agent:heartbeat，勿在此设置。
    await redis.hset(agent_status_key(user_id, agent_id), mapping=snapshot.to_redis_hash())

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
    """读取 Agent 实时状态（Hash 字段集，值一律为字符串）。

    Java ``AgentServiceImpl`` 读不到（``entries()`` 为空）时即当「不存在」，故本函数
    在键不存在（``hgetall`` 返回空）时返回 ``None``，保持既有语义。
    """
    redis = get_redis()
    data = await redis.hgetall(agent_status_key(user_id, agent_id))
    if not data:
        return None
    return dict(data)


async def clear_agent_status(user_id: int, agent_id: int) -> None:
    """清除 Agent 实时状态（Agent 停止/关闭时调用）。"""
    redis = get_redis()
    await redis.delete(agent_status_key(user_id, agent_id))


# ---------------------------------------------------------------------------
# 私有短期记忆（第 3 象限；ADR §6 / D43：List + TTL 30 分钟）
# ---------------------------------------------------------------------------


def agent_short_term_key(user_id: int, agent_id: int) -> str:
    """构造私有短期记忆 Redis 键，如 ``session:agent:1:2``（D43）。"""
    return AGENT_SHORT_TERM_KEY_TEMPLATE.format(user_id=user_id, agent_id=agent_id)


def _encode_short_term_entry(
    *, role: str, content: str, extra: Optional[dict[str, Any]] = None
) -> str:
    """把一条短期上下文编码为 JSON 文本（Redis List 元素）。"""
    payload: dict[str, Any] = {"role": role, "content": content, "at": utc_now_iso8601_ms()}
    if extra:
        payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def _decode_short_term_entry(raw: Any) -> dict[str, Any]:
    """解码 List 元素；非法项降级为 ``{"content": <原文>}``，不抛异常。"""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    text = str(raw)
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return {"content": text}
    return parsed if isinstance(parsed, dict) else {"content": text}


async def append_short_term_memory(
    *,
    user_id: int,
    agent_id: int,
    content: str,
    role: str = "user",
    extra: Optional[dict[str, Any]] = None,
    ttl: int = AGENT_SHORT_TERM_TTL_SECONDS,
    max_items: int = AGENT_SHORT_TERM_MAX_ITEMS,
) -> int:
    """向**私有短期记忆**（``session:agent:{user_id}:{agent_id}``，List）追加一条上下文。

    - ``rpush`` 追加到列表尾部（时间序）；
    - ``ltrim`` 仅保留最近 ``max_items`` 条，避免 List 无界增长；
    - ``expire`` 设置 **TTL 30 分钟**（D43）；每次写入都刷新 TTL；
    - 返回写入后列表长度。
    """
    if not content:
        raise ApiError(ErrorCode.PARAM_INVALID, "短期记忆内容不能为空", http_status=400)
    redis = get_redis()
    key = agent_short_term_key(user_id, agent_id)
    await redis.rpush(key, _encode_short_term_entry(role=role, content=content, extra=extra))
    if max_items > 0:
        await redis.ltrim(key, -max_items, -1)
    await redis.expire(key, ttl)
    return int(await redis.llen(key))


async def list_short_term_memories(
    *,
    user_id: int,
    agent_id: int,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    """读取私有短期记忆（时间升序）；``limit`` 给定则只返回**最近** ``limit`` 条。"""
    redis = get_redis()
    key = agent_short_term_key(user_id, agent_id)
    raw_items = await redis.lrange(key, 0, -1)
    items = [_decode_short_term_entry(item) for item in raw_items]
    if limit is not None and limit >= 0:
        return items[-limit:] if limit else []
    return items


async def clear_short_term_memories(*, user_id: int, agent_id: int) -> int:
    """清空私有短期记忆（会话结束时调用），返回删除的键数量。"""
    redis = get_redis()
    return int(await redis.delete(agent_short_term_key(user_id, agent_id)))


# ---------------------------------------------------------------------------
# 运行中任务注册表（M1-E：多 Agent / 多进程可见性）
# ---------------------------------------------------------------------------
#
# 背景（P2落地设计 §3.1.2 约束 2 / M1-E 已知陷阱③）：
#   ``orchestrator._running_tasks`` 是**进程内**的 ``task_id -> TaskRunContext`` 表，
#   多进程部署时各进程看不到彼此，无法据此判断「同一 Agent 是否已在其它进程运行任务」。
#   本模块提供 ``RunningTaskRegistry``：默认**单进程内存**实现（无需 Redis，可离线单测），
#   并预留**可选 Redis 镜像**（``mirror_to_redis=True`` 时 best-effort 写入，失败静默降级）。
#
# 【上报条件】Redis 镜像使用新键 ``task:run:{task_id}``；启用前须按 ADR §6 在键规范中补录，
#            故默认关闭（仅内存），保持「不新增未登记 Redis 键」的边界铁律。

#: 运行中任务注册表 Redis 键模板（Hash）—— 启用镜像前须 ADR §6 补录
RUNNING_TASK_KEY_TEMPLATE = "task:run:{task_id}"

#: 运行中任务注册表 Redis 镜像 TTL（秒）：兜底防止进程崩溃后残留脏数据
RUNNING_TASK_TTL_SECONDS = 3600


@dataclass
class RunningTaskEntry:
    """一条「运行中任务」注册项（含父任务关联，支撑子任务分组）。"""

    task_id: int
    parent_task_id: Optional[int] = None
    agent_id: Optional[int] = None
    user_id: Optional[int] = None
    status: str = "running"
    updated_at: str = ""

    def to_redis_hash(self) -> dict[str, str]:
        """转换为 Redis Hash 字段映射（值一律字符串；``None`` 写空串）。"""
        return {
            "parent_task_id": "" if self.parent_task_id is None else str(self.parent_task_id),
            "agent_id": "" if self.agent_id is None else str(self.agent_id),
            "user_id": "" if self.user_id is None else str(self.user_id),
            "status": self.status,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_redis_hash(cls, task_id: int, data: dict[str, Any]) -> "RunningTaskEntry":
        """由 Redis Hash 还原注册项（空串/缺失 → ``None``）。"""

        def _as_int(value: Any) -> Optional[int]:
            text = str(value or "").strip()
            return int(text) if text else None

        return cls(
            task_id=task_id,
            parent_task_id=_as_int(data.get("parent_task_id")),
            agent_id=_as_int(data.get("agent_id")),
            user_id=_as_int(data.get("user_id")),
            status=str(data.get("status") or "running"),
            updated_at=str(data.get("updated_at") or ""),
        )


def running_task_key(task_id: int) -> str:
    """构造运行中任务注册表 Redis 键，如 ``task:run:1001``。"""
    return RUNNING_TASK_KEY_TEMPLATE.format(task_id=task_id)


class RunningTaskRegistry:
    """运行中任务注册表（默认内存；可选 Redis 镜像实现多进程可见）。

    - 内存实现为**权威源**（单进程内一致）；
    - ``mirror_to_redis=True`` 时对每个写操作额外 best-effort 镜像到 Redis
      （``hset`` + ``expire``）；Redis 不可用时静默降级，**不阻塞**主流程。
    """

    def __init__(
        self,
        *,
        mirror_to_redis: bool = False,
        redis_client: Any = None,
        ttl_seconds: int = RUNNING_TASK_TTL_SECONDS,
        time_source: Any = None,
    ) -> None:
        self._store: dict[int, RunningTaskEntry] = {}
        self._mirror = mirror_to_redis
        self._redis = redis_client
        self._ttl = ttl_seconds
        self._now = time_source or utc_now_iso8601_ms

    # ---------------- 内存（权威源） ----------------

    def register(
        self,
        *,
        task_id: int,
        parent_task_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        status: str = "running",
    ) -> RunningTaskEntry:
        """登记（或覆盖）一个运行中任务。"""
        entry = RunningTaskEntry(
            task_id=task_id,
            parent_task_id=parent_task_id,
            agent_id=agent_id,
            user_id=user_id,
            status=status,
            updated_at=self._now(),
        )
        self._store[task_id] = entry
        self._mirror_entry(entry)
        return entry

    def update_status(self, task_id: int, status: str) -> Optional[RunningTaskEntry]:
        """更新运行中任务状态（不存在返回 ``None``）。"""
        entry = self._store.get(task_id)
        if entry is None:
            return None
        entry.status = status
        entry.updated_at = self._now()
        self._mirror_entry(entry)
        return entry

    def unregister(self, task_id: int) -> None:
        """注销运行中任务（任务结束/释放时调用）。"""
        self._store.pop(task_id, None)
        self._delete_mirror(task_id)

    def get(self, task_id: int) -> Optional[RunningTaskEntry]:
        return self._store.get(task_id)

    def list(self) -> list[RunningTaskEntry]:
        return list(self._store.values())

    def by_parent(self, parent_task_id: int) -> list[RunningTaskEntry]:
        """列出某父任务下的全部运行中注册项（子任务分组，供 WS 展示多 Agent 状态）。"""
        return [e for e in self._store.values() if e.parent_task_id == parent_task_id]

    def is_running(self, task_id: int) -> bool:
        return task_id in self._store

    def running_agent_ids(self) -> set[int]:
        """当前正在运行任务的 Agent 集合（用于「同一 Agent 并发 ≤1」约束）。"""
        return {e.agent_id for e in self._store.values() if e.agent_id is not None}

    def clear(self) -> None:
        for task_id in list(self._store):
            self._delete_mirror(task_id)
        self._store.clear()

    # ---------------- Redis 镜像（best-effort，失败静默降级） ----------------

    def _resolve_redis(self) -> Any:
        if self._redis is None:
            try:
                self._redis = get_redis()
            except Exception:  # noqa: BLE001 - Redis 不可用时降级为纯内存
                self._redis = False
        return self._redis or None

    def _mirror_entry(self, entry: RunningTaskEntry) -> None:
        if not self._mirror:
            return
        redis = self._resolve_redis()
        if redis is None:
            return
        try:
            import asyncio

            asyncio.get_running_loop().create_task(
                self._write_mirror(redis, entry)
            )
        except RuntimeError:
            # 无运行中的事件循环（同步上下文）：跳过镜像，内存仍为权威源
            pass

    async def _write_mirror(self, redis: Any, entry: RunningTaskEntry) -> None:
        try:
            key = running_task_key(entry.task_id)
            await redis.hset(key, mapping=entry.to_redis_hash())
            await redis.expire(key, self._ttl)
        except Exception as exc:  # noqa: BLE001 - 镜像失败不得影响主流程
            logger.debug("运行中任务 Redis 镜像写入失败：task_id=%s error=%s", entry.task_id, exc)

    def _delete_mirror(self, task_id: int) -> None:
        if not self._mirror:
            return
        redis = self._resolve_redis()
        if redis is None:
            return
        try:
            import asyncio

            asyncio.get_running_loop().create_task(redis.delete(running_task_key(task_id)))
        except RuntimeError:
            pass


def get_running_task_registry() -> RunningTaskRegistry:
    """进程内单例运行中任务注册表（默认纯内存，不依赖 Redis）。"""
    global _running_task_registry
    if _running_task_registry is None:
        _running_task_registry = RunningTaskRegistry()
    return _running_task_registry


_running_task_registry: Optional[RunningTaskRegistry] = None


__all__ = [
    "AGENT_SHORT_TERM_KEY_TEMPLATE",
    "AGENT_SHORT_TERM_MAX_ITEMS",
    "AGENT_SHORT_TERM_TTL_SECONDS",
    "AGENT_STATUS_KEY_TEMPLATE",
    "RUNNING_TASK_KEY_TEMPLATE",
    "RUNNING_TASK_TTL_SECONDS",
    "AgentStatusSnapshot",
    "RunningTaskEntry",
    "RunningTaskRegistry",
    "agent_short_term_key",
    "agent_status_key",
    "append_short_term_memory",
    "clear_agent_status",
    "clear_short_term_memories",
    "close_redis",
    "get_agent_status",
    "get_redis",
    "get_running_task_registry",
    "list_short_term_memories",
    "running_task_key",
    "set_agent_status",
]