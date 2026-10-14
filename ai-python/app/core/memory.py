"""本文件用途
------------
记忆系统（四象限：共享/私有 × 长期/短期）的读写入口。

依据契约
--------
- ``doc/架构决策记录.md``
  - §5 边界铁律 1：业务表只有 Java 能写；Python **仅**对 ``agent_memories``、``memory_vectors``
    两张表有直连读写权限；``agent_configs`` 只读
  - §6 数据归属：表 14 ``agent_memories``（私有 + 长期）、表 15 ``memory_vectors``（向量索引元数据）
  - **D33**：P1-P2 记忆只做 **2 象限**（私有长期 + 私有短期）；第 4 象限「全局短期」推 P3 后期
  - **D43**：私有短期记忆 Redis 键 ``session:agent:{user_id}:{agent_id}``（List，TTL 30 分钟）
- ``doc/电子规划/p2/P2落地设计.md`` §3.4（本文件把原 ``TODO(P3)`` 按 D33 收敛到 **P2** 范围）
- ``doc/安全沙箱设计.md``
  - §3.4 SQL 全部参数化、最小权限；§六 所有查询必须带 ``user_id`` 条件做多用户隔离
- ``database/schema.sql``：
  - ``agent_memories``：``user_id`` / ``agent_id`` / ``category`` / ``content`` / ``source`` /
    ``vector_id`` / ``expiry_type`` / ``is_deleted``；
    M1 增量列：``workspace_id`` / ``version`` / ``confidence`` / ``verified`` / ``valid_until`` / ``acl``

主要责任模块
------------
core 层；由 ``app/core/orchestrator.py`` 在对话/任务结束后调用，
向量读写委托 ``app/services/vector_store.py``，全局记忆落库走 ``app/services/java_callback.py``。

写入权限矩阵（硬约束）
----------------------
| 记忆类型 | 存储位置 | Python 权限 |
|---|---|---|
| 私有长期（agent_memories） | MySQL 直连 | 读 + 写 |
| 向量索引（memory_vectors） | MySQL 直连 | 读 + 写（P3 启用） |
| 共享长期（global_memories） | 仅 Java 可写 | 经 ``/api/v1/callback/memories`` 回调 |
| 私有短期（session:agent:*） | Redis（D43） | 读 + 写（见 ``app/core/state.py``） |

M1-C 要点
---------
1. 私有长期记忆：写入 / 查询 / 软删（Python 直连 ``agent_memories``）；
2. 元数据：``version`` / ``confidence`` / ``verified`` / ``valid_until``；
3. 并发：**版本号乐观锁**（``WHERE version = ?``，冲突则**重读重试**），**不得**无条件覆盖；
4. ACL：**条目级 + 字段级**可见范围，未授权访问由**程序拒绝**（不依赖提示词）。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.config import settings
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError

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

#: 可信度枚举（agent_memories.confidence，M1 增量列）
MEMORY_CONFIDENCE_LEVELS: tuple[str, ...] = ("low", "medium", "high")

#: ACL 条目级可见范围（agent_memories.acl.entry.scope）
ACL_ENTRY_SCOPES: tuple[str, ...] = ("private", "explicit", "workspace", "public")

#: 可随更新修改的列白名单（**不含** ``version``/``is_deleted``，防止绕过乐观锁）
MUTABLE_MEMORY_FIELDS: frozenset[str] = frozenset(
    {
        "workspace_id",
        "category",
        "content",
        "source",
        "vector_id",
        "expiry_type",
        "confidence",
        "verified",
        "valid_until",
        "acl",
    }
)

#: 可返回字段全集（字段级 ACL 在返回前按此逐字段裁剪）
RETURNABLE_MEMORY_FIELDS: tuple[str, ...] = (
    "id",
    "user_id",
    "agent_id",
    "workspace_id",
    "category",
    "content",
    "source",
    "vector_id",
    "expiry_type",
    "is_deleted",
    "version",
    "confidence",
    "verified",
    "valid_until",
    "acl",
    "created_at",
    "updated_at",
)

#: ``agent_memories`` 查询列清单（顺序固定，便于断言）
_SELECT_COLUMNS = ", ".join(RETURNABLE_MEMORY_FIELDS)


@dataclass
class AgentMemoryRecord:
    """私有长期记忆记录（agent_memories）。

    仅承载**可由 Python 直连写入**的列；``id``/``version``/``created_at``/``updated_at``
    由数据库或本模块维护，调用方不必填写。
    """

    user_id: int
    agent_id: int
    category: str
    content: str
    source: str = "ai_auto"
    vector_id: Optional[str] = None
    expiry_type: str = "permanent"
    workspace_id: Optional[int] = None
    confidence: Optional[str] = None
    verified: bool = False
    valid_until: Optional[str] = None
    acl: Optional[dict[str, Any]] = None
    memory_id: Optional[int] = None
    version: int = 1


# ---------------------------------------------------------------------------
# 异常（ACL / 并发，均复用冻结错误码，靠 http_status 区分语义）
# ---------------------------------------------------------------------------


class MemoryAccessDeniedError(ApiError):
    """ACL 未授权访问私有记忆（条目级或字段级）。

    复用冻结码 ``FORBIDDEN``(40301) + HTTP 403，由**程序强制拒绝**，
    不得只靠提示词约束（M1-C【已知陷阱】③）。
    """

    def __init__(self, field: Optional[str] = None) -> None:
        message = "无权访问该私有记忆" if field is None else f"无权访问该记忆字段：{field}"
        super().__init__(code=ErrorCode.FORBIDDEN, message=message, http_status=403)
        self.field = field


class MemoryConflictError(ApiError):
    """版本号乐观锁冲突（并发更新），重试耗尽后抛出。

    复用冻结码 ``INTERNAL_ERROR``(50001) + HTTP 409，表示「请重读后重试」，
    **不得**在此之前无条件覆盖（M1-C【已知陷阱】②）。
    """

    def __init__(self, memory_id: int, expected_version: int) -> None:
        super().__init__(
            code=ErrorCode.INTERNAL_ERROR,
            message="记忆已被并发修改，请重读后重试",
            http_status=409,
        )
        self.memory_id = memory_id
        self.expected_version = expected_version


# ---------------------------------------------------------------------------
# 引擎（惰性创建；测试可 monkeypatch ``get_engine`` 返回内存引擎）
# ---------------------------------------------------------------------------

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
            raise NotImplementedYetError("SQLAlchemy 未安装，记忆直连不可用") from exc
        _engine = create_engine(settings.mysql_url, pool_pre_ping=True, future=True)
    return _engine


def dispose_engine() -> None:
    """释放连接池（应用关闭时调用）。"""
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None


def _now_str() -> str:
    """UTC 时间戳（``YYYY-MM-DD HH:MM:SS``，字符串按字典序即时间序）。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _execute(sql: str, params: dict[str, Any], *, want_id: bool = False) -> int:
    """执行写语句（参数化，禁止拼接）；返回自增主键或受影响行数。"""
    from sqlalchemy import text

    engine = get_engine()
    with engine.begin() as conn:
        result = conn.execute(text(sql), params)
        if want_id:
            lastrowid = getattr(result, "lastrowid", None)
            if lastrowid is None:  # pragma: no cover - 方言未回填时的兜底
                raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500)
            return int(lastrowid)
        return int(result.rowcount or 0)


def _fetch_all(sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """执行查询语句，返回行字典列表（``acl`` 已解析为 dict）。"""
    from sqlalchemy import text

    engine = get_engine()
    with engine.connect() as conn:
        result = conn.execute(text(sql), params)
        return [_row_to_dict(row) for row in result.mappings().all()]


def _fetch_one(sql: str, params: dict[str, Any]) -> Optional[dict[str, Any]]:
    rows = _fetch_all(sql, params)
    return rows[0] if rows else None


# ---------------------------------------------------------------------------
# ACL（条目级 + 字段级）—— 全部为**纯函数**，可独立单测，且不依赖数据库
# ---------------------------------------------------------------------------


def _parse_acl(raw: Any) -> Optional[dict[str, Any]]:
    """把 ``acl`` 列（JSON 文本）解析为 dict；非法值按 ``None`` 处理。"""
    if raw is None or raw == "":
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("acl 字段非合法 JSON，按空策略（private）处理")
        return None
    return parsed if isinstance(parsed, dict) else None


def normalize_acl(acl: Any) -> dict[str, Any]:
    """规整 ACL 策略为固定结构：

    ``{"entry": {"scope": <private|explicit|workspace|public>, "agents": [int, ...]},
       "fields": {<field>: "*" | [int, ...]}}``

    缺省（``None``/空/非法）→ 条目 **private**、无字段限制。
    """
    raw = _parse_acl(acl) if not isinstance(acl, dict) else acl
    raw = raw or {}
    entry_raw = raw.get("entry") or {}
    scope = entry_raw.get("scope") or "private"
    if scope not in ACL_ENTRY_SCOPES:
        scope = "private"
    agents_raw = entry_raw.get("agents") or []
    agents: list[int] = []
    if isinstance(agents_raw, (list, tuple)):
        for item in agents_raw:
            try:
                agents.append(int(item))
            except (TypeError, ValueError):
                continue

    fields_raw = raw.get("fields") or {}
    fields: dict[str, Any] = {}
    if isinstance(fields_raw, dict):
        for name, spec in fields_raw.items():
            if spec == "*":
                fields[str(name)] = "*"
            elif isinstance(spec, (list, tuple)):
                ids: list[int] = []
                for item in spec:
                    try:
                        ids.append(int(item))
                    except (TypeError, ValueError):
                        continue
                fields[str(name)] = ids
            else:
                try:
                    fields[str(name)] = [int(spec)]
                except (TypeError, ValueError):
                    fields[str(name)] = []

    return {"entry": {"scope": scope, "agents": agents}, "fields": fields}


def can_read_entry(
    acl: Any,
    *,
    requester_user_id: int,
    requester_agent_id: int,
    owner_user_id: int,
    owner_agent_id: int,
    workspace_id: Optional[int] = None,
    requester_workspace_id: Optional[int] = None,
) -> bool:
    """条目级 ACL 判定：请求方是否有权读取该记忆条目。

    同 Agent（``requester_agent_id == owner_agent_id``）即**属主**，始终可读。
    """
    if requester_agent_id == owner_agent_id:
        return True
    scope = normalize_acl(acl)["entry"]["scope"]
    if scope == "private":
        return False
    if scope == "public":
        return requester_user_id == owner_user_id
    if scope == "workspace":
        if workspace_id is None or requester_workspace_id is None:
            return False
        return int(workspace_id) == int(requester_workspace_id)
    if scope == "explicit":
        return requester_agent_id in normalize_acl(acl)["entry"]["agents"]
    return False  # pragma: no cover - normalize_acl 已限定取值


def is_field_readable(
    acl: Any,
    field_name: str,
    *,
    entry_readable: bool,
    requester_agent_id: int,
    is_owner: bool = False,
) -> bool:
    """字段级 ACL 判定：在条目可读的前提下，请求方是否可见某字段。

    - 属主可见全部字段；
    - 字段未在 ``acl.fields`` 中声明 → 继承条目级结论（可见）；
    - 声明为 ``"*"`` → 可见；声明为 Agent ID 列表 → 命中才可见。
    """
    if is_owner:
        return True
    if not entry_readable:
        return False
    spec = normalize_acl(acl)["fields"].get(field_name)
    if spec is None:
        return True
    if spec == "*":
        return True
    return requester_agent_id in spec


def allowed_read_fields(
    acl: Any,
    *,
    requester_agent_id: int,
    owner_agent_id: int,
    entry_readable: bool,
) -> set[str]:
    """返回请求方可读字段全集（属主为全集）。"""
    if not entry_readable:
        return set()
    is_owner = requester_agent_id == owner_agent_id
    if is_owner:
        return set(RETURNABLE_MEMORY_FIELDS)
    return {
        name
        for name in RETURNABLE_MEMORY_FIELDS
        if is_field_readable(
            acl,
            name,
            entry_readable=True,
            requester_agent_id=requester_agent_id,
            is_owner=False,
        )
    }


def assert_field_readable(
    acl: Any,
    field_name: str,
    *,
    entry_readable: bool,
    requester_agent_id: int,
    is_owner: bool = False,
) -> None:
    """字段级 ACL **程序拒绝**：未授权即抛 ``MemoryAccessDeniedError``。"""
    if not is_field_readable(
        acl,
        field_name,
        entry_readable=entry_readable,
        requester_agent_id=requester_agent_id,
        is_owner=is_owner,
    ):
        raise MemoryAccessDeniedError(field_name)


def _dump_acl(acl: Any) -> Optional[str]:
    """把 ACL 策略序列化为 JSON 文本（写库前调用）；``None`` 保持 ``None``。

    原样保留调用方结构（读取侧由 ``normalize_acl`` 负责规整与容错），
    仅在入参是 dict 时做一次合法性规整校验。
    """
    if acl is None:
        return None
    if isinstance(acl, str):
        _parse_acl(acl)  # 校验合法性
        return acl
    if isinstance(acl, dict):
        normalize_acl(acl)  # 校验（不改变存储结构）
        return json.dumps(acl, ensure_ascii=False)
    raise ApiError(ErrorCode.PARAM_INVALID, "ACL 策略格式不合法", http_status=400)


def _row_to_dict(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["acl"] = _parse_acl(data.get("acl"))
    if data.get("verified") is not None:
        data["verified"] = int(data["verified"])
    if data.get("is_deleted") is not None:
        data["is_deleted"] = int(data["is_deleted"])
    return data


def _validate_common(
    *,
    category: Optional[str] = None,
    expiry_type: Optional[str] = None,
    confidence: Optional[str] = None,
    source: Optional[str] = None,
) -> None:
    if category is not None and category not in AGENT_MEMORY_CATEGORIES:
        raise ApiError(ErrorCode.PARAM_INVALID, "记忆分类不合法", http_status=400)
    if expiry_type is not None and expiry_type not in AGENT_MEMORY_EXPIRY_TYPES:
        raise ApiError(ErrorCode.PARAM_INVALID, "过期策略不合法", http_status=400)
    if confidence is not None and confidence not in MEMORY_CONFIDENCE_LEVELS:
        raise ApiError(ErrorCode.PARAM_INVALID, "可信度取值不合法", http_status=400)


# ---------------------------------------------------------------------------
# 私有长期记忆：写入 / 查询 / 软删（Python 直连 agent_memories）
# ---------------------------------------------------------------------------


async def write_agent_memory(record: AgentMemoryRecord) -> int:
    """写入一条私有长期记忆，返回 ``agent_memories.id``。

    - 全参数化 INSERT（禁止字符串拼接，doc/安全沙箱设计.md §3.4）；
    - 多用户隔离：强制携带 ``user_id``；
    - ``version`` 初始为 1（乐观锁基线），``is_deleted`` 恒为 0；
    - 向量索引（``memory_vectors`` / ChromaDB）属 **P3**，此处**不**生成向量。
    """
    if not record.content:
        raise ApiError(ErrorCode.PARAM_INVALID, "记忆内容不能为空", http_status=400)
    _validate_common(
        category=record.category,
        expiry_type=record.expiry_type,
        confidence=record.confidence,
        source=record.source,
    )
    now = _now_str()
    sql = (
        "INSERT INTO agent_memories ("
        "user_id, agent_id, workspace_id, category, content, source, vector_id, "
        "expiry_type, is_deleted, version, confidence, verified, valid_until, acl, "
        "created_at, updated_at) VALUES ("
        ":user_id, :agent_id, :workspace_id, :category, :content, :source, :vector_id, "
        ":expiry_type, 0, :version, :confidence, :verified, :valid_until, :acl, "
        ":created_at, :updated_at)"
    )
    params = {
        "user_id": record.user_id,
        "agent_id": record.agent_id,
        "workspace_id": record.workspace_id,
        "category": record.category,
        "content": record.content,
        "source": record.source,
        "vector_id": record.vector_id,
        "expiry_type": record.expiry_type,
        "version": 1,
        "confidence": record.confidence,
        "verified": 1 if record.verified else 0,
        "valid_until": record.valid_until,
        "acl": _dump_acl(record.acl),
        "created_at": now,
        "updated_at": now,
    }
    return _execute(sql, params, want_id=True)


async def get_agent_memory(
    *, user_id: int, agent_id: int, memory_id: int, include_deleted: bool = False
) -> Optional[dict[str, Any]]:
    """按主键读取**属主范围**内的一条私有长期记忆（未命中返回 ``None``）。"""
    sql = (
        f"SELECT {_SELECT_COLUMNS} FROM agent_memories "
        "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id"
    )
    if not include_deleted:
        sql += " AND is_deleted = 0"
    return _fetch_one(
        sql, {"memory_id": memory_id, "user_id": user_id, "agent_id": agent_id}
    )


async def list_agent_memories(
    *,
    user_id: int,
    agent_id: int,
    include_deleted: bool = False,
    include_expired: bool = False,
) -> list[dict[str, Any]]:
    """列出一个 Agent 的私有长期记忆（属主视图）。

    所有查询必须带 ``user_id`` 条件做多用户隔离（doc/安全沙箱设计.md §六）；
    默认过滤软删除项与**已过期项**（``valid_until`` 早于当前时刻即不再复用）。
    """
    sql = (
        f"SELECT {_SELECT_COLUMNS} FROM agent_memories "
        "WHERE user_id = :user_id AND agent_id = :agent_id"
    )
    params: dict[str, Any] = {"user_id": user_id, "agent_id": agent_id}
    if not include_deleted:
        sql += " AND is_deleted = 0"
    if not include_expired:
        sql += " AND (valid_until IS NULL OR valid_until > :now)"
        params["now"] = _now_str()
    sql += " ORDER BY id DESC"
    return _fetch_all(sql, params)


async def read_agent_memory(
    *,
    owner_user_id: int,
    memory_id: int,
    requester_user_id: int,
    requester_agent_id: int,
    requester_workspace_id: Optional[int] = None,
    fields: Optional[list[str]] = None,
    include_deleted: bool = False,
) -> Optional[dict[str, Any]]:
    """跨 Agent 读取私有长期记忆，**强制 ACL 校验**（条目级 + 字段级）。

    - 条目级未授权 → 抛 ``MemoryAccessDeniedError``（**程序拒绝**，非提示词约束）；
    - 字段级：返回前按 ACL 裁剪；若显式请求了未授权字段 → 抛 ``MemoryAccessDeniedError``；
    - 记录不存在 → 返回 ``None``。
    """
    sql = f"SELECT {_SELECT_COLUMNS} FROM agent_memories WHERE id = :memory_id AND user_id = :user_id"
    if not include_deleted:
        sql += " AND is_deleted = 0"
    row = _fetch_one(sql, {"memory_id": memory_id, "user_id": owner_user_id})
    if row is None:
        return None

    entry_readable = can_read_entry(
        row.get("acl"),
        requester_user_id=requester_user_id,
        requester_agent_id=requester_agent_id,
        owner_user_id=row["user_id"],
        owner_agent_id=row["agent_id"],
        workspace_id=row.get("workspace_id"),
        requester_workspace_id=requester_workspace_id,
    )
    is_owner = requester_agent_id == row["agent_id"]

    if fields is not None:
        for name in fields:
            assert_field_readable(
                row.get("acl"),
                name,
                entry_readable=entry_readable,
                requester_agent_id=requester_agent_id,
                is_owner=is_owner,
            )

    if not entry_readable and not is_owner:
        raise MemoryAccessDeniedError()

    readable = allowed_read_fields(
        row.get("acl"),
        requester_agent_id=requester_agent_id,
        owner_agent_id=row["agent_id"],
        entry_readable=True,
    )
    wanted = set(fields) if fields is not None else None
    result: dict[str, Any] = {}
    for name, value in row.items():
        if name not in readable:
            continue
        if wanted is not None and name not in wanted and name != "id":
            continue
        result[name] = value
    return result


async def update_agent_memory(
    *,
    user_id: int,
    agent_id: int,
    memory_id: int,
    changes: dict[str, Any],
    expected_version: int,
    max_retries: int = 3,
) -> dict[str, Any]:
    """以**版本号乐观锁**更新私有长期记忆（CAS），冲突则重读重试。

    - 更新语句恒带 ``WHERE ... AND version = :expected_version`` 且 ``version = version + 1``；
      **绝不**无条件覆盖（M1-C【已知陷阱】②）；
    - 首次尝试使用调用方传入的 ``expected_version``；冲突后**重读最新 version**再试，
      最多 ``max_retries`` 次；仍冲突 → 抛 ``MemoryConflictError``（HTTP 409）；
    - ``changes`` 仅允许 ``MUTABLE_MEMORY_FIELDS``（**禁止**直接改 ``version``/``is_deleted``）。
    """
    if not changes:
        raise ApiError(ErrorCode.PARAM_INVALID, "更新内容不能为空", http_status=400)
    illegal = set(changes) - MUTABLE_MEMORY_FIELDS
    if illegal:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"不允许更新的字段：{sorted(illegal)}",
            http_status=400,
        )
    _validate_common(
        category=changes.get("category"),
        expiry_type=changes.get("expiry_type"),
        confidence=changes.get("confidence"),
    )

    set_clauses: list[str] = []
    params: dict[str, Any] = {
        "memory_id": memory_id,
        "user_id": user_id,
        "agent_id": agent_id,
    }
    for name, value in changes.items():
        set_clauses.append(f"{name} = :{name}")
        if name == "acl":
            params[name] = _dump_acl(value)
        elif name == "verified":
            params[name] = 1 if value else 0
        else:
            params[name] = value
    set_clauses.append("version = version + 1")
    set_clauses.append("updated_at = :updated_at")

    sql = (
        f"UPDATE agent_memories SET {', '.join(set_clauses)} "
        "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id "
        "AND version = :expected_version AND is_deleted = 0"
    )

    attempts = max(0, int(max_retries)) + 1
    for attempt in range(attempts):
        if attempt == 0:
            expected = expected_version
        else:
            current = await get_agent_memory(
                user_id=user_id, agent_id=agent_id, memory_id=memory_id
            )
            if current is None:
                raise ApiError(ErrorCode.NOT_FOUND, "记忆不存在", http_status=404)
            expected = int(current["version"])

        params["expected_version"] = expected
        params["updated_at"] = _now_str()
        rowcount = _execute(sql, params)
        if rowcount > 0:
            updated = await get_agent_memory(
                user_id=user_id, agent_id=agent_id, memory_id=memory_id
            )
            if updated is None:  # pragma: no cover - 更新后必存在
                raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500)
            return updated

    raise MemoryConflictError(memory_id, expected_version)


async def delete_agent_memory(
    *,
    user_id: int,
    memory_id: int,
    agent_id: Optional[int] = None,
    hard: bool = False,
) -> None:
    """删除私有长期记忆（默认**软删** ``is_deleted=1``；``hard=True`` 才物理删除）。

    软删同时 ``version = version + 1``，使并发的旧版本更新立即失效。
    """
    conditions = "id = :memory_id AND user_id = :user_id"
    params: dict[str, Any] = {"memory_id": memory_id, "user_id": user_id}
    if agent_id is not None:
        conditions += " AND agent_id = :agent_id"
        params["agent_id"] = agent_id

    if hard:
        sql = f"DELETE FROM agent_memories WHERE {conditions}"
        _execute(sql, params)
        return

    sql = (
        "UPDATE agent_memories SET is_deleted = 1, version = version + 1, "
        f"updated_at = :updated_at WHERE {conditions}"
    )
    params["updated_at"] = _now_str()
    _execute(sql, params)


# ---------------------------------------------------------------------------
# 记忆提取（LLM）→ 写私有长期
# ---------------------------------------------------------------------------

_EXTRACT_PROMPT_HEADER = (
    "你是记忆抽取器。请从下面的对话中抽取**值得长期记住**的私有记忆条目，"
    "只输出 JSON 数组，不要解释、不要代码块。每个元素形如："
    '{"category": "task_preference|experience|user_interaction_pattern", '
    '"content": "…", "confidence": "low|medium|high"}。'
    "若无可抽取内容，输出 []。\n\n对话：\n"
)


def _build_extract_prompt(dialogue: str) -> str:
    """拼接抽取提示词（**不用** ``str.format``，避免提示词内 JSON 花括号被当占位符）。"""
    return _EXTRACT_PROMPT_HEADER + dialogue


def _parse_extract_json(raw: str) -> list[dict[str, Any]]:
    """解析 LLM 返回的 JSON 数组（容忍 ```json 代码块与前后噪声）。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1 or end < start:
        return []
    try:
        parsed = json.loads(text[start : end + 1])
    except (TypeError, ValueError):
        return []
    return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []


async def extract_memories(
    *,
    user_id: int,
    agent_id: int,
    conversation: list[dict[str, Any]],
    workspace_id: Optional[int] = None,
) -> list[AgentMemoryRecord]:
    """用 LLM 从对话中抽取私有长期记忆（返回记录，**不落库**）。

    LLM 失败或输出不可解析时**降级为空列表**（不阻塞主链路，M1-B 同类兜底原则）。
    共享长期记忆经 ``/api/v1/callback/memories`` 回调 Java 落库，不在此处写入。
    """
    if not conversation:
        return []

    from app.core import llm  # 局部导入：便于单测 monkeypatch app.core.llm.build_chat_model

    dialogue = "\n".join(
        f"{item.get('role', 'unknown')}: {item.get('content', '')}" for item in conversation
    )
    try:
        model = llm.build_chat_model("chat", temperature=0.2)
        response = await model.ainvoke(_build_extract_prompt(dialogue))
    except Exception as exc:  # noqa: BLE001 - LLM 失败降级，不回显堆栈
        logger.warning("记忆提取失败，降级为空列表：%s", type(exc).__name__)
        return []

    content = getattr(response, "content", None)
    raw = content if isinstance(content, str) else str(content or "")
    items = _parse_extract_json(raw)

    records: list[AgentMemoryRecord] = []
    for item in items:
        category = item.get("category")
        text = (item.get("content") or "").strip()
        if not text or category not in AGENT_MEMORY_CATEGORIES:
            continue
        confidence = item.get("confidence")
        if confidence not in MEMORY_CONFIDENCE_LEVELS:
            confidence = None
        records.append(
            AgentMemoryRecord(
                user_id=user_id,
                agent_id=agent_id,
                category=category,
                content=text,
                source="ai_auto",
                confidence=confidence,
                workspace_id=workspace_id,
            )
        )
    return records


async def extract_and_store_memories(
    *,
    user_id: int,
    agent_id: int,
    conversation: list[dict[str, Any]],
    workspace_id: Optional[int] = None,
    acl: Optional[dict[str, Any]] = None,
) -> list[int]:
    """抽取私有长期记忆并**直连写入** ``agent_memories``，返回新增记忆 id 列表。"""
    records = await extract_memories(
        user_id=user_id, agent_id=agent_id, conversation=conversation, workspace_id=workspace_id
    )
    ids: list[int] = []
    for record in records:
        if acl is not None and record.acl is None:
            record.acl = acl
        ids.append(await write_agent_memory(record))
    return ids


# ---------------------------------------------------------------------------
# 向量索引元数据（memory_vectors）—— **P3 启用**（D38：ChromaDB 推后）
# ---------------------------------------------------------------------------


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
    """在 ``memory_vectors`` 写入向量索引元数据，返回其主键 id。

    TODO(P3)：D38 将 ChromaDB 向量检索推至 P3，本函数随向量能力一并启用，
    当前保持未实现（不写假实现，doc/多Agent执行计划.md §1.4）。
    """
    raise NotImplementedYetError("TODO(P3)：向量索引元数据写入随 ChromaDB（D38）在 P3 启用")


__all__ = [
    "ACL_ENTRY_SCOPES",
    "AGENT_MEMORY_CATEGORIES",
    "AGENT_MEMORY_EXPIRY_TYPES",
    "MEMORY_CONFIDENCE_LEVELS",
    "MEMORY_VECTOR_TYPES",
    "MUTABLE_MEMORY_FIELDS",
    "RETURNABLE_MEMORY_FIELDS",
    "AgentMemoryRecord",
    "MemoryAccessDeniedError",
    "MemoryConflictError",
    "allowed_read_fields",
    "assert_field_readable",
    "can_read_entry",
    "delete_agent_memory",
    "dispose_engine",
    "extract_and_store_memories",
    "extract_memories",
    "get_agent_memory",
    "get_engine",
    "is_field_readable",
    "list_agent_memories",
    "normalize_acl",
    "read_agent_memory",
    "record_vector_index",
    "update_agent_memory",
    "write_agent_memory",
]