"""本文件用途
------------
Agent 运行时状态存储与实时推送：写 Redis 供 Java 读取，同时经 WebSocket 直推前端。

同时承载**私有短期记忆**（四象限之「私有 + 短期」，第 3 象限）：
Redis 键 ``session:agent:{user_id}:{agent_id}``（**List**，**TTL 30 分钟**，ADR D43）。

以及**共享短期记忆**（四象限之「共享 + 短期」，第 2 象限，T30）：
Redis 键 ``session:global:{user_id}``（**Hash**，**TTL 30 分钟**，最多 20 条，
字段名 ``e{13 位毫秒}{4 位 hex}``，值 ``{"content","source","at"}``）；
由 orchestrator 在任务收尾时写入结论摘要，跨 Agent 共享。

依据契约
--------
- ``doc/架构决策记录.md``
  - §3 服务拓扑：``Python --WebSocket--> Vue`` 实时链路**不绕 Java**（§5 边界铁律 2）
  - §7 命名规范（D5）：Redis 键 ``snake_case`` + 冒号分层，示例 ``agent:status:{user_id}:{agent_id}``
  - §5/§6 边界与数据归属：Java 直连 Redis 读取 Agent 状态（ADR D2 / R3）
  - §6 数据归属 / **D33**（P1-P2 只做 2 象限）/ **D43**：私有短期记忆键
    ``session:agent:{user_id}:{agent_id}``，类型 **List**，TTL **30 分钟**
- ``doc/电子规划/p1/P1落地设计.md`` §6.2：``agent:status:{user_id}:{agent_id}`` 为 **Hash**，
  字段 ``status/task_id/message/agent_name/updated_at``；
  **R-10P**：Hash TTL 默认 **90s（可配）**，每次写状态续期（30s run 心跳 < 90s TTL），
  Java 读取按 ``updated_at`` 回落 idle（另一键 ``agent:heartbeat:{agent_id}`` 本模块不涉及）。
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

import hashlib
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode
from app.schemas.ws_events import AgentStatus, build_agent_status, utc_now_iso8601_ms

logger = logging.getLogger(__name__)

#: Redis 键模板 —— doc/架构决策记录.md §7 命名规范（D5，示例键即 agent:status:{user_id}:{agent_id}）
AGENT_STATUS_KEY_TEMPLATE = "agent:status:{user_id}:{agent_id}"

#: Agent 状态 Hash 的 TTL（秒，R-10P）：默认 90s，写入即续期。
#: 取值口径：30s run 心跳 < 90s TTL，避免执行中的 Agent 瞬变 idle；
#: 进程崩溃后最多 90s 残留，Java 侧再按 ``updated_at`` 回落 idle。
AGENT_STATUS_TTL_SECONDS = 90

#: TTL 覆盖环境变量（R-10P「可配」；非正数/非法值回落默认 90s）
AGENT_STATUS_TTL_ENV = "VERBOT_AGENT_STATUS_TTL_SECONDS"

#: 私有短期记忆 Redis 键模板 —— ADR §6 / D43（List）
#: P4.5 S3（2026-11-03）：键尾部追加 ``:s:{session_id}``，按 Session 分桶；
#: ``session_id`` 为空时回退旧的 ``:ws:{digest}`` 键（迁移期一次性续跑）。
AGENT_SHORT_TERM_KEY_TEMPLATE = "session:agent:{user_id}:{agent_id}"

#: 私有短期记忆 TTL（秒）—— ADR §6 / D43 定案：**30 分钟**
AGENT_SHORT_TERM_TTL_SECONDS = 30 * 60

#: 单个 Agent 私有短期记忆保留的最大条数（超出丢弃最旧项，避免 List 无界增长）
AGENT_SHORT_TERM_MAX_ITEMS = 50

#: 共享短期记忆 Redis 键模板 —— schema.sql §十二 / P3落地设计 §3.4（**Hash**）
GLOBAL_SHORT_TERM_KEY_TEMPLATE = "session:global:{user_id}"

#: 共享短期记忆 TTL（秒）—— schema.sql §十二：**30 分钟**（每次写入刷新，不累加）
GLOBAL_SHORT_TERM_TTL_SECONDS = 30 * 60

#: 共享短期记忆最大条数（超出按字段名升序淘汰最旧，ADR/§3.4 定案：20 条）
GLOBAL_SHORT_TERM_MAX_ITEMS = 20

#: 共享短期记忆来源枚举（字段值 ``source``）
GLOBAL_SHORT_TERM_SOURCES: tuple[str, ...] = ("auto_summary", "manual")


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


def agent_status_ttl_seconds() -> int:
    """读取 ``agent:status`` Hash 的 TTL（秒）。

    优先级：``settings.agent_status_ttl_seconds``（若未来配置项新增）>
    环境变量 ``VERBOT_AGENT_STATUS_TTL_SECONDS`` > 默认 90s。
    非法/非正值一律回落默认，避免写入无 TTL 或立即过期。
    """
    configured = getattr(settings, "agent_status_ttl_seconds", None)
    raw = configured if configured is not None else os.getenv(AGENT_STATUS_TTL_ENV)
    try:
        ttl = int(raw) if raw not in (None, "") else AGENT_STATUS_TTL_SECONDS
    except (TypeError, ValueError):
        logger.warning("Agent 状态 TTL 配置非法（%r），回落默认 %ss", raw, AGENT_STATUS_TTL_SECONDS)
        return AGENT_STATUS_TTL_SECONDS
    return ttl if ttl > 0 else AGENT_STATUS_TTL_SECONDS


_redis_client: Any = None


def create_redis():
    """新建一个 Redis 异步客户端（**不与进程内单例共享**）。

    给「自己有独立事件循环」的线程用——典型是唤醒守护进程：它跑在线程里，
    复用 ``get_redis()`` 的单例会抛 ``Future attached to a different loop``。
    """
    try:
        import redis.asyncio as aioredis
        from redis.asyncio.retry import Retry
        from redis.backoff import NoBackoff
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的可读报错
        logger.error("redis 客户端未安装，无法写入 Agent 实时状态")
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc
    return aioredis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        # 未配置 REDIS_PASSWORD 时为 None（兼容无密码实例）；配置后由 redis-py 自动 AUTH。
        password=settings.redis_password.get_secret_value() or None,
        decode_responses=True,
        # 本机 Redis server 为 5.0（RESP2-only），而 redis-py 新版默认走 RESP3
        # （连接即发 HELLO 3，被 5.0 拒绝）；显式回落 RESP2 以兼容既有服务端。
        # 若日后服务端升级到 ≥6，可删除本参数恢复 RESP3。
        protocol=2,
        # Redis 不可用时快速失败并降级（redis-py 8 默认重试 10 次 + 指数退避会长时间挂起）。
        retry=Retry(NoBackoff(), 0),
        socket_connect_timeout=float(
            getattr(settings, "redis_socket_connect_timeout_seconds", 2.0) or 2.0
        ),
        socket_timeout=float(getattr(settings, "redis_socket_timeout_seconds", 2.0) or 2.0),
    )


def get_redis():
    """获取进程内 Redis 异步客户端（惰性创建、按需导入）。"""
    global _redis_client
    if _redis_client is None:
        _redis_client = create_redis()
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
      1. 以 ``agent:status:{user_id}:{agent_id}`` 为键写 **Hash**（§6.2 字段集），
         并 ``expire`` **90s（可配）** —— 每次写入即续期（R-10P），
         使 Java ``AgentServiceImpl`` 的 ``opsForHash().entries()`` 读到最新状态；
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
    key = agent_status_key(user_id, agent_id)
    # Hash 写入（§6.2）：字段集不变；R-10P 起带 TTL 90s，写状态即续期。
    await redis.hset(key, mapping=snapshot.to_redis_hash())
    try:
        await redis.expire(key, agent_status_ttl_seconds())
    except Exception as exc:  # noqa: BLE001 - 续期失败不推翻已写入的状态
        logger.warning(
            "Agent 状态 TTL 续期失败（task_id=%s agent_id=%s）：%s",
            task_id, agent_id, type(exc).__name__,
        )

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
    读取侧不伪造任何字段（不补 idle、不改写 status）。
    """
    redis = get_redis()
    data = await redis.hgetall(agent_status_key(user_id, agent_id))
    if not data:
        return None
    return dict(data)


async def touch_agent_status(
    user_id: int, agent_id: int, *, ttl: Optional[int] = None
) -> bool:
    """心跳续期（R-10P）：只刷新 ``updated_at`` + TTL，不改 status/task_id/message。

    - 键不存在时不创建（避免留下只有 updated_at 的半截 Hash，读侧不伪造）；
    - 不推送 WS（心跳不应刷屏）；
    - 返回是否实际续期；Redis 异常吞掉（心跳循环本就 best-effort）。
    """
    key = agent_status_key(user_id, agent_id)
    try:
        redis = get_redis()
        exists = getattr(redis, "exists", None)
        if exists is None or not await exists(key):
            return False
        await redis.hset(key, mapping={"updated_at": utc_now_iso8601_ms()})
        await redis.expire(key, ttl if ttl is not None else agent_status_ttl_seconds())
        return True
    except Exception as exc:  # noqa: BLE001 - 续期失败不阻断心跳/任务
        logger.debug(
            "Agent 状态心跳续期失败（user_id=%s agent_id=%s）：%s",
            user_id, agent_id, type(exc).__name__,
        )
        return False


async def clear_agent_status(user_id: int, agent_id: int) -> None:
    """清除 Agent 实时状态（Agent 停止/关闭时调用）。"""
    redis = get_redis()
    await redis.delete(agent_status_key(user_id, agent_id))


# ---------------------------------------------------------------------------
# 私有短期记忆（第 3 象限；ADR §6 / D43：List + TTL 30 分钟）
# ---------------------------------------------------------------------------


def _workspace_digest(workspace_path: Optional[str]) -> str:
    """把工作区路径压成 12 位摘要，用作短期记忆的隔离段。

    为什么必须隔离：短期记忆原本只按「用户 + Agent」存。
    换一个工作区再问"这里有什么文件"，模型会拿上一个工作区的答案直接回
    —— 实测就发生过（在 demo-workspace 问过的结果被复述到另一个目录）。
    用摘要而不是原路径：路径含 ``:`` / ``\\``，直接拼进 Redis 键既不安全也不好读。
    """
    if not workspace_path:
        return "none"
    normalized = os.path.normcase(os.path.abspath(os.path.expanduser(str(workspace_path))))
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]


def agent_short_term_key(
    user_id: int,
    agent_id: int,
    workspace_path: Optional[str] = None,
    session_id: Optional[str] = None,
) -> str:
    """构造私有短期记忆 Redis 键（D43 + P4.5 §7.3）。

    - ``session_id`` 非空 → ``session:agent:{user_id}:{agent_id}:s:{session_id}``，
      同一 Agent 在不同 Session 下的上下文互不可见；
    - ``session_id`` 为空 → 回退旧键 ``session:agent:{user_id}:{agent_id}:ws:{digest}``，
      仅供迁移期（Java 尚未下发 session_id）续跑用；旧键不再作为新写入主路径。
    """
    base = AGENT_SHORT_TERM_KEY_TEMPLATE.format(user_id=user_id, agent_id=agent_id)
    if session_id:
        return f"{base}:s:{session_id}"
    return f"{base}:ws:{_workspace_digest(workspace_path)}"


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
    workspace_path: Optional[str] = None,
    session_id: Optional[str] = None,
    role: str = "user",
    extra: Optional[dict[str, Any]] = None,
    ttl: int = AGENT_SHORT_TERM_TTL_SECONDS,
    max_items: int = AGENT_SHORT_TERM_MAX_ITEMS,
) -> int:
    """向**私有短期记忆**（``session:agent:{user_id}:{agent_id}:s:{session_id}``，List）追加一条上下文。

    - ``rpush`` 追加到列表尾部（时间序）；
    - ``ltrim`` 仅保留最近 ``max_items`` 条，避免 List 无界增长；
    - ``expire`` 设置 **TTL 30 分钟**（D43）；每次写入都刷新 TTL；
    - 返回写入后列表长度。
    """
    if not content:
        raise ApiError(ErrorCode.PARAM_INVALID, "短期记忆内容不能为空", http_status=400)
    redis = get_redis()
    key = agent_short_term_key(user_id, agent_id, workspace_path, session_id)
    await redis.rpush(key, _encode_short_term_entry(role=role, content=content, extra=extra))
    if max_items > 0:
        await redis.ltrim(key, -max_items, -1)
    await redis.expire(key, ttl)
    return int(await redis.llen(key))


async def list_short_term_memories(
    *,
    user_id: int,
    agent_id: int,
    workspace_path: Optional[str] = None,
    session_id: Optional[str] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    """读取私有短期记忆（时间升序）；``limit`` 给定则只返回**最近** ``limit`` 条。

    ``session_id`` 必须与写入时一致，否则读到的是别的会话的上下文；
    ``session_id`` 为空时回退旧工作区键（迁移期续跑）。
    """
    redis = get_redis()
    key = agent_short_term_key(user_id, agent_id, workspace_path, session_id)
    raw_items = await redis.lrange(key, 0, -1)
    items = [_decode_short_term_entry(item) for item in raw_items]
    if limit is not None and limit >= 0:
        return items[-limit:] if limit else []
    return items


async def clear_short_term_memories(
    *,
    user_id: int,
    agent_id: int,
    workspace_path: Optional[str] = None,
    session_id: Optional[str] = None,
) -> int:
    """清空私有短期记忆（会话结束时调用），返回删除的键数量。"""
    redis = get_redis()
    return int(
        await redis.delete(agent_short_term_key(user_id, agent_id, workspace_path, session_id))
    )


#: 会话摘要的 Redis TTL：比短期记忆长（7 天），让手动压缩的产物跨多轮任务存活。
SESSION_SUMMARY_TTL_SECONDS = 7 * 24 * 3600


def session_summary_key(
    user_id: int,
    agent_id: int,
    session_id: str,
) -> str:
    """会话摘要键：与短期记忆同前缀，``:summary`` 后缀，避免混进消息列表。"""
    return f"{agent_short_term_key(user_id, agent_id, session_id=session_id)}:summary"


async def set_session_summary(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
    content: str,
    ttl: int = SESSION_SUMMARY_TTL_SECONDS,
) -> None:
    """写入/覆盖会话摘要（Redis 单键，不带进消息列表）。"""
    if not session_id or not content:
        return
    redis = get_redis()
    key = session_summary_key(user_id, agent_id, session_id)
    await redis.set(key, content)
    await redis.expire(key, ttl)


async def get_session_summary(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
) -> Optional[str]:
    """读取会话摘要；不存在/Redis 不可用时返回 None（fail-soft）。"""
    if not session_id:
        return None
    try:
        redis = get_redis()
        raw = await redis.get(session_summary_key(user_id, agent_id, session_id))
    except Exception:  # noqa: BLE001 - 摘要读取失败不阻断任务
        return None
    if raw is None:
        return None
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    text = str(raw).strip()
    return text or None


async def rewrite_short_term_memories(
    *,
    user_id: int,
    agent_id: int,
    entries: list[dict[str, Any]],
    workspace_path: Optional[str] = None,
    session_id: Optional[str] = None,
    ttl: int = AGENT_SHORT_TERM_TTL_SECONDS,
) -> int:
    """用给定条目**整体替换**私有短期记忆（会话压缩后重写），返回写入条数。

    每条 ``entries`` 形如 ``{"role": "user"|"assistant", "content": "..."}``；
    空列表等价于清空。写入后刷新 TTL（与追加路径同口径）。
    """
    redis = get_redis()
    key = agent_short_term_key(user_id, agent_id, workspace_path, session_id)
    encoded = [
        _encode_short_term_entry(
            role=str(item.get("role") or "assistant"),
            content=str(item.get("content") or ""),
        )
        for item in entries
        if str(item.get("content") or "").strip()
    ]
    # 2026-12-16 修复（P1-2）：delete + rpush 必须原子。
    # 原实现两条命令之间崩溃会清空记忆；并发任务在这段窗口写入的消息会被 delete 丢掉。
    pipe = redis.pipeline(transaction=True)
    pipe.delete(key)
    if encoded:
        pipe.rpush(key, *encoded)
    if ttl > 0:
        pipe.expire(key, ttl)
    await pipe.execute()
    return len(encoded)


#: 会话压缩锁 TTL：必须大于「LLM 摘要 30s + DB 写入 + 余量」，避免压缩未完成锁先过期
SESSION_COMPACT_LOCK_TTL_SECONDS = 120

#: 释放锁时比对 token，避免 A 的锁过期后 B 拿到锁、A 结束时误删 B 的锁
_RELEASE_LOCK_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] "
    "then return redis.call('del', KEYS[1]) else return 0 end"
)


def session_compact_lock_key(user_id: int, agent_id: int, session_id: str) -> str:
    """会话压缩锁键：与短期记忆同分桶，确保「同一会话同一时间只有一次压缩」。"""
    return (
        f"{AGENT_SHORT_TERM_KEY_TEMPLATE.format(user_id=user_id, agent_id=agent_id)}"
        f":s:{session_id}:compact-lock"
    )


async def acquire_session_compact_lock(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
    token: str,
    ttl: int = SESSION_COMPACT_LOCK_TTL_SECONDS,
) -> bool:
    """抢占会话压缩锁（SET NX EX）；False = 该会话已有压缩在进行。

    Redis 不可用时直接抛异常，由调用方按 503/500 处理——压缩是显式用户操作，
    不能像旁路能力那样 fail-open，否则并发压缩会互相覆盖短期记忆。
    """
    redis = get_redis()
    key = session_compact_lock_key(user_id, agent_id, session_id)
    return bool(await redis.set(key, token, nx=True, ex=max(1, int(ttl))))


async def release_session_compact_lock(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
    token: str,
) -> None:
    """释放会话压缩锁（Lua 比对 token；失败只告警，不覆盖调用方异常）。"""
    try:
        redis = get_redis()
        key = session_compact_lock_key(user_id, agent_id, session_id)
        await redis.eval(_RELEASE_LOCK_LUA, 1, key, token)
    except Exception as exc:  # noqa: BLE001 - 锁过期后自然释放，不阻塞响应
        logger.warning(
            "释放会话压缩锁失败（等待 TTL 过期）：session=%s err=%s",
            session_id,
            type(exc).__name__,
        )


# ---------------------------------------------------------------------------
# 共享短期记忆（第 2 象限；schema.sql §十二 / P3落地设计 §3.4：Hash + TTL 30 分钟）
# ---------------------------------------------------------------------------
#
# ``session:global:{user_id}`` 是**跨服务契约**（Java / Python 都会读）：
#   field = entry_id = ``e{13 位毫秒时间戳}{4 位随机十六进制}``，等宽前缀保证
#           按字段名升序即时间序，淘汰最旧无需解析字段值；
#   value = ``{"content": "...", "source": "auto_summary"|"manual", "at": "ISO8601ms"}``。
# 只存**跨 Agent 有效**的结论摘要，不塞对话流水（那是私有短期）。


def global_short_term_key(user_id: int) -> str:
    """构造共享短期记忆 Redis 键，如 ``session:global:1``。"""
    return GLOBAL_SHORT_TERM_KEY_TEMPLATE.format(user_id=user_id)


_entry_id_lock = threading.Lock()
_last_entry_millis = -1
_entry_seq = 0


def _new_global_entry_id(now_ms: Optional[int] = None) -> str:
    """生成共享短期记忆字段名：``e{13 位毫秒}{4 位 hex}``（等宽、可排序）。

    同一毫秒内用递增序号（0,1,2…）填充后 4 位，而不是随机 hex：
    写入顺序与字段名字典序一致，「最近 N 条」才不会因随机后缀取错。
    时钟回拨时沿用上次毫秒并继续递增，保证单调。
    """
    global _last_entry_millis, _entry_seq
    millis = int(time.time() * 1000) if now_ms is None else int(now_ms)
    with _entry_id_lock:
        if millis > _last_entry_millis:
            _last_entry_millis = millis
            _entry_seq = 0
        else:
            millis = _last_entry_millis
            _entry_seq += 1
            if _entry_seq > 0xFFFF:
                _last_entry_millis = millis + 1
                millis = _last_entry_millis
                _entry_seq = 0
        return f"e{millis:013d}{_entry_seq:04x}"


async def append_global_short_term_memory(
    user_id: int,
    content: str,
    source: str = "auto_summary",
    *,
    ttl: int = GLOBAL_SHORT_TERM_TTL_SECONDS,
    max_items: int = GLOBAL_SHORT_TERM_MAX_ITEMS,
) -> str:
    """向**共享短期记忆**（``session:global:{user_id}``，Hash）追加一条结论摘要。

    - ``hset`` 写入 ``entry_id -> {"content","source","at"}``；
    - 条数超过 ``max_items`` 时按字段名升序删除最旧项（不解析值）；
    - 每次写入都 ``expire`` 刷新 **TTL 1800 秒**（不累加）；
    - 返回写入的 ``entry_id``。
    """
    text = (content or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "共享短期记忆内容不能为空", http_status=400)
    if source not in GLOBAL_SHORT_TERM_SOURCES:
        raise ApiError(
            ErrorCode.PARAM_INVALID, f"不支持的来源：{source}", http_status=400
        )
    redis = get_redis()
    key = global_short_term_key(user_id)
    entry_id = _new_global_entry_id()
    payload = json.dumps(
        {"content": text, "source": source, "at": utc_now_iso8601_ms()},
        ensure_ascii=False,
    )
    await redis.hset(key, entry_id, payload)
    if max_items > 0:
        size = int(await redis.hlen(key))
        if size > max_items:
            field_names = sorted(await redis.hkeys(key))
            overdue = field_names[: size - max_items]
            if overdue:
                await redis.hdel(key, *overdue)
    await redis.expire(key, ttl)
    return entry_id


async def list_global_short_term_memories(
    user_id: int, limit: int = GLOBAL_SHORT_TERM_MAX_ITEMS
) -> list[dict[str, Any]]:
    """读取共享短期记忆（**时间升序**）；``limit`` 给定则只返回**最近**若干条。

    每项形如 ``{"entry_id": ..., "content": ..., "source": ..., "at": ...}``。
    """
    redis = get_redis()
    mapping = await redis.hgetall(global_short_term_key(user_id)) or {}
    items: list[dict[str, Any]] = []
    for entry_id in sorted(mapping):
        entry = dict(_decode_short_term_entry(mapping[entry_id]))
        entry["entry_id"] = entry_id
        items.append(entry)
    if limit is not None and limit >= 0:
        return items[-limit:] if limit else []
    return items


async def clear_global_short_term_memories(user_id: int) -> int:
    """清空某用户的共享短期记忆，返回删除的键数量。"""
    redis = get_redis()
    return int(await redis.delete(global_short_term_key(user_id)))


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


# ---------------------------------------------------------------------------
# 任务运行中模式切换（Plan → Goal）：Java 经内部端点写入，ReAct 循环每轮读取
# ---------------------------------------------------------------------------

TASK_MODE_OVERRIDE_KEY = "task:mode:{task_id}"
TASK_MODE_OVERRIDE_TTL_SECONDS = 21600


async def set_task_mode_override(
    task_id: int, command_mode: str, *, ttl_seconds: int = TASK_MODE_OVERRIDE_TTL_SECONDS
) -> None:
    """写入运行中任务的有效模式覆盖（仅允许 goal；Redis 不可用时抛出，调用方回滚）。"""
    mode = str(command_mode or "").strip().lower()
    if mode != "goal":
        raise ValueError("运行中模式切换仅支持 goal")
    redis = get_redis()
    key = TASK_MODE_OVERRIDE_KEY.format(task_id=int(task_id))
    # 保留原命令模式供审计/排障，值只记目标模式与写入时间（不含任何正文/密钥）
    await redis.hset(key, mapping={"command_mode": mode, "updated_at": utc_now_iso8601_ms()})
    await redis.expire(key, max(60, int(ttl_seconds)))


async def get_task_mode_override(task_id: int) -> Optional[str]:
    """读取运行中任务模式覆盖；不存在/Redis 异常返回 None（不得阻断任务）。"""
    try:
        redis = get_redis()
        key = TASK_MODE_OVERRIDE_KEY.format(task_id=int(task_id))
        value = await redis.hget(key, "command_mode")
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        text = str(value or "").strip().lower()
        return text or None
    except Exception:  # noqa: BLE001 - 读取覆盖失败按无覆盖处理
        return None


async def clear_task_mode_override(task_id: int) -> None:
    """清理任务模式覆盖（任务终态/测试清理；失败忽略）。"""
    try:
        redis = get_redis()
        await redis.delete(TASK_MODE_OVERRIDE_KEY.format(task_id=int(task_id)))
    except Exception:  # noqa: BLE001
        pass


__all__ = [
    "AGENT_SHORT_TERM_KEY_TEMPLATE",
    "AGENT_SHORT_TERM_MAX_ITEMS",
    "AGENT_SHORT_TERM_TTL_SECONDS",
    "AGENT_STATUS_KEY_TEMPLATE",
    "AGENT_STATUS_TTL_ENV",
    "AGENT_STATUS_TTL_SECONDS",
    "RUNNING_TASK_KEY_TEMPLATE",
    "RUNNING_TASK_TTL_SECONDS",
    "AgentStatusSnapshot",
    "RunningTaskEntry",
    "RunningTaskRegistry",
    "agent_short_term_key",
    "agent_status_key",
    "agent_status_ttl_seconds",
    "append_short_term_memory",
    "clear_agent_status",
    "clear_short_term_memories",
    "SESSION_SUMMARY_TTL_SECONDS",
    "get_session_summary",
    "rewrite_short_term_memories",
    "session_summary_key",
    "set_session_summary",
    "close_redis",
    "create_redis",
    "get_agent_status",
    "get_redis",
    "TASK_MODE_OVERRIDE_KEY",
    "TASK_MODE_OVERRIDE_TTL_SECONDS",
    "clear_task_mode_override",
    "get_running_task_registry",
    "get_task_mode_override",
    "set_task_mode_override",
    "list_short_term_memories",
    "running_task_key",
    "set_agent_status",
    "touch_agent_status",
]