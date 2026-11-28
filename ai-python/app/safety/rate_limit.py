"""本文件用途
------------
L1 维度 6：按 Agent 分桶的工具调用频率限制（每 Agent 每分钟 ≤ ``tool_rate_limit_per_min``）。

依据契约
--------
- ``doc/安全沙箱设计.md`` §三 维度 6：每 Agent 每分钟 ≤ **60** 次，超限 429。
- ``doc/电子规划/p1/P1落地设计.md`` §9.2：限流复用冻结码 ``TOO_MANY_REQUESTS``(42901) + HTTP 429。
- ``doc/电子规划/p1/P1落地设计.md`` §4.5：``web_search`` 虽出站目标是固定百炼域名，但仍计入限流。
- ``doc/架构决策记录.md`` §6：键 ``ratelimit:{user_id}:{agent_id}``（String + TTL 60s）。

设计说明
--------
1. **分桶键 = agent_id**（`agent_configs` 归属单一 user，故 agent 维度即含 user 维度）。
   ADR §6 的键名含 ``user_id`` 槽位，调用方暂未透传时以 ``0`` 占位（见 ``rate_limit_key``）。
2. **固定分钟窗口**（``floor(now / 60)``）：窗口序号由调用方时间算出并**传入脚本**，
   故单测注入的 ``now`` 依然生效（不依赖 Redis 服务端时钟）。
3. **P2（T25）改 Redis 分布式计数**：多 worker 下各进程共享同一计数，
   消除「进程内计数被 worker 数放大」的偏差。

   - 计数由一段 **Lua 脚本**原子完成（``GET`` → 同窗口则 +1、跨窗口则重置 → ``SET ... EX 60``），
     既保持「对齐分钟窗口」语义，又只用 **ADR §6 已登记的那一个键**（不加窗口后缀、不新增键）。
   - 使用**同步** Redis 客户端：``check_rate_limit`` 是同步函数、被 4 个工具模块同步调用
     （``file_tools`` / ``web_tools`` / ``system_tools`` / ``exec_tools``）；改异步会波及
     这些模块，超出 T25 可写路径。同步客户端设**短超时**（0.2s）以限制最坏阻塞。
   - **Redis 不可用时回退进程内计数**（fail-soft）：阈值不变，绝不因缓存故障放开限流；
     但跨进程计数在故障期间退化为单进程（记录 WARN）。
   - 连续失败后进入**冷却期**，避免每次调用都付出连接超时代价。

4. ⚠️ 阈值**不得**因本改动放宽（T25 已知陷阱①）：仍取 ``settings.tool_rate_limit_per_min``。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

from app.core.config import settings
from app.schemas.common import RateLimitedError

logger = logging.getLogger(__name__)

#: 固定窗口长度（秒）
WINDOW_SECONDS = 60

#: 限流 Redis 键模板 —— ADR §6（String + TTL 60s）
RATE_LIMIT_KEY_TEMPLATE = "ratelimit:{user_id}:{agent_id}"

#: 同步 Redis 操作超时（秒）。取小值以限制「Redis 故障时阻塞事件循环」的最坏代价。
REDIS_TIMEOUT_SECONDS = 0.2

#: 连续失败后的冷却时长（秒）：期间不再尝试 Redis，直接用进程内计数
REDIS_COOLDOWN_SECONDS = 5.0

#: 原子计数脚本：同窗口自增、跨窗口重置，并刷新 TTL。
#: ARGV[1]=窗口序号 ARGV[2]=TTL(秒)；返回该窗口内的当前计数。
_INCR_SCRIPT = """
local v = redis.call('GET', KEYS[1])
local win = ARGV[1]
local ttl = tonumber(ARGV[2])
if v then
  local sep = string.find(v, ':')
  local w = string.sub(v, 1, sep - 1)
  local c = tonumber(string.sub(v, sep + 1))
  if w == win then
    c = c + 1
  else
    c = 1
  end
  v = win .. ':' .. c
else
  v = win .. ':1'
end
redis.call('SET', KEYS[1], v, 'EX', ttl)
return tonumber(string.sub(v, string.find(v, ':') + 1))
"""


def rate_limit_key(agent_id: int, user_id: Optional[int] = None) -> str:
    """构造限流 Redis 键，如 ``ratelimit:0:1``（ADR §6）。

    ``user_id`` 暂未由工具层透传（工具入参只有 ``agent_id``），故以 ``0`` 占位；
    由于 ``agent_configs`` 归属单一 user，按 agent 分桶与按 (user, agent) 分桶等价。
    """
    return RATE_LIMIT_KEY_TEMPLATE.format(user_id=0 if user_id is None else user_id, agent_id=agent_id)


# ---------------------------------------------------------------------------
# 进程内计数（Redis 不可用时的回退；亦为 P1 原实现）
# ---------------------------------------------------------------------------

_lock = threading.Lock()
#: agent_id -> (window_index, count_in_window)
_buckets: dict[int, tuple[int, int]] = {}


def _inprocess_incr(agent_id: int, window: int) -> int:
    """进程内计数自增并返回当前窗口计数。"""
    with _lock:
        current_window, count = _buckets.get(agent_id, (window, 0))
        if current_window != window:
            current_window, count = window, 0
        count += 1
        _buckets[agent_id] = (current_window, count)
        return count


# ---------------------------------------------------------------------------
# Redis 分布式计数（同步客户端 + 冷却期）
# ---------------------------------------------------------------------------

_sync_client: Any = None
#: 冷却截止时间戳（monotonic）；在此之前不再尝试 Redis
_redis_cooldown_until: float = 0.0
#: 本进程已使用过的限流键（供 reset_rate_limit_state 清理，仅单测需要）
_touched_keys: set[str] = set()


def _default_redis_factory() -> Any:
    """创建同步 Redis 客户端（惰性、按需导入）。"""
    import redis  # noqa: WPS433

    return redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        # 与 state.create_redis 一致：未配置 REDIS_PASSWORD 时为 None（兼容无密码实例），
        # 配置后由 redis-py 自动 AUTH（启用 requirepass 后不传会 NOAUTH 并回退进程内限流）。
        password=settings.redis_password.get_secret_value() or None,
        decode_responses=True,
        # 与本项目其它 Redis 客户端保持一致：本机服务端为 5.0（RESP2-only）。
        protocol=2,
        socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
        socket_timeout=REDIS_TIMEOUT_SECONDS,
    )


#: Redis 客户端工厂（单测可替换为假件；返回 ``None`` 表示不使用 Redis）
_redis_factory: Callable[[], Any] = _default_redis_factory


def _get_sync_redis() -> Any:
    """取同步 Redis 客户端（惰性创建；失败返回 ``None`` 并进入冷却）。"""
    global _sync_client
    if _sync_client is None:
        try:
            _sync_client = _redis_factory()
        except Exception as exc:  # noqa: BLE001 - 依赖缺失/构造失败 → 回退
            logger.warning("限流 Redis 客户端不可用，回退进程内计数：%s", type(exc).__name__)
            return None
    return _sync_client


def _redis_incr(key: str, window: int) -> Optional[int]:
    """经 Redis 原子自增并返回计数；任何异常返回 ``None``（调用方回退进程内）。"""
    global _redis_cooldown_until
    now_mono = time.monotonic()
    if now_mono < _redis_cooldown_until:
        return None

    client = _get_sync_redis()
    if client is None:
        _redis_cooldown_until = now_mono + REDIS_COOLDOWN_SECONDS
        return None

    try:
        count = client.eval(_INCR_SCRIPT, 1, key, str(window), str(WINDOW_SECONDS))
        _touched_keys.add(key)
        return int(count)
    except Exception as exc:  # noqa: BLE001 - Redis 故障不得影响主流程
        logger.warning(
            "限流 Redis 计数失败，进入 %ss 冷却并回退进程内计数：%s",
            REDIS_COOLDOWN_SECONDS, type(exc).__name__,
        )
        _redis_cooldown_until = now_mono + REDIS_COOLDOWN_SECONDS
        return None


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------


def check_rate_limit(
    agent_id: int,
    *,
    limit: Optional[int] = None,
    now: Optional[float] = None,
    user_id: Optional[int] = None,
) -> None:
    """记一次工具调用并校验是否超限。

    Args:
        agent_id: Agent 主键，作为分桶键。
        limit: 覆盖默认阈值（次/分钟）；默认取 ``settings.tool_rate_limit_per_min``。
        now: 覆盖当前时间戳（秒），仅供单测注入。
        user_id: 可选用户维度（ADR §6 键含该槽位；工具层暂不透传）。

    Raises:
        RateLimitedError: 同一 Agent 在当前分钟窗口内的调用计数超过阈值（42901 / 429）。
    """
    cap = settings.tool_rate_limit_per_min if limit is None else limit
    timestamp = time.time() if now is None else now
    window = int(timestamp // WINDOW_SECONDS)

    key = rate_limit_key(agent_id, user_id)
    count = _redis_incr(key, window)
    if count is None:
        # Redis 不可用：回退进程内计数（阈值不变，绝不放开）
        count = _inprocess_incr(agent_id, window)

    if count > cap:
        raise RateLimitedError(f"请求过于频繁：单 Agent 每分钟最多 {cap} 次工具调用")


def reset_rate_limit_state() -> None:
    """清空限流计数（进程内 + Redis 中本进程用过的键）；**仅供单测使用**。

    业务代码不得调用：清空分布式计数等于短时放开限流。
    """
    with _lock:
        _buckets.clear()
    global _redis_cooldown_until
    _redis_cooldown_until = 0.0

    if not _touched_keys:
        return
    client = _sync_client
    if client is None:
        _touched_keys.clear()
        return
    try:
        client.delete(*sorted(_touched_keys))
    except Exception as exc:  # noqa: BLE001 - 清理失败不影响测试判定
        logger.debug("清理限流 Redis 键失败：%s", type(exc).__name__)
    finally:
        _touched_keys.clear()


def _reset_redis_client() -> None:
    """丢弃同步 Redis 客户端单例（仅供单测使用）。"""
    global _sync_client
    _sync_client = None


__all__ = [
    "RATE_LIMIT_KEY_TEMPLATE",
    "WINDOW_SECONDS",
    "check_rate_limit",
    "rate_limit_key",
    "reset_rate_limit_state",
]
