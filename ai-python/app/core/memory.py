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

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from app.context.security import scrub_secrets as _redact_secrets
from app.core import learning, learning_rules
from app.core.config import settings
from app.core.prompts.memory_extract import (
    EXTRACT_PROMPT_HEADER as _EXTRACT_PROMPT_HEADER,
    build_memory_extract_prompt as _build_extract_prompt,
)
from app.schemas.common import ApiError, ErrorCode, NotImplementedYetError

logger = logging.getLogger(__name__)

#: 记忆分类（agent_memories.category）—— database/schema.sql 表 14
AGENT_MEMORY_CATEGORIES: tuple[str, ...] = (
    "task_preference",
    "experience",
    "user_interaction_pattern",
)

#: 记忆分类（global_memories.category）—— database/schema.sql 表 13；
#: 由 ``contracts/openapi/java-api.yaml#CallbackMemoryRequest`` 的 enum 固定，与私有分类**不同**
GLOBAL_MEMORY_CATEGORIES: tuple[str, ...] = (
    "preference",
    "personal_info",
    "habit",
    "special_memory",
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

#: 记忆治理（R-09）：单次抽取每类最多保留的条数（私有 / 共享各自独立计数）
MEMORY_EXTRACT_MAX_ITEMS: int = 5

#: 记忆治理（R-09）：单条记忆的最大字符数（超出按字符截断）
MEMORY_EXTRACT_MAX_CHARS: int = 500

#: 记忆治理（R-09）：共享长期记忆由 AI 抽取写入时的初始审核状态（R-09J 迁移列）
MEMORY_REVIEW_STATUS_PENDING: str = "pending"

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
# 异步包装：同步 SQLAlchemy 调用放入工作线程，避免阻塞 asyncio 事件循环
# ---------------------------------------------------------------------------


async def _aexecute(sql: str, params: dict[str, Any], *, want_id: bool = False) -> int:
    return await asyncio.to_thread(_execute, sql, params, want_id=want_id)


async def _afetch_all(sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return await asyncio.to_thread(_fetch_all, sql, params)


async def _afetch_one(sql: str, params: dict[str, Any]) -> Optional[dict[str, Any]]:
    return await asyncio.to_thread(_fetch_one, sql, params)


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
    - **R-09**：落库前 :func:`scrub_memory_content` 扫描，命中敏感信息（密钥/密码/token/
      Authorization/身份证/银行卡）**拒绝写入**并审计（只记类别/长度，不记正文）；
    - ``version`` 初始为 1（乐观锁基线），``is_deleted`` 恒为 0；
    - 落库成功后同步向量索引（Chroma + ``memory_vectors``）并回写 ``vector_id``；
      索引失败 **fail-soft**（记忆已保存，只记 ``logger.error``，可经
      ``reindex_agent_memories`` 补偿）。
    """
    if not record.content:
        raise ApiError(ErrorCode.PARAM_INVALID, "记忆内容不能为空", http_status=400)
    # R-09：落库前 scrub（私有记忆保持直连写入，但同样拒绝敏感内容；
    # 审计只记类别/长度，不记正文）
    cleaned_content, secret_kinds = scrub_memory_content(record.content)
    if secret_kinds:
        logger.warning(
            "私有长期记忆写入命中敏感信息，拒绝落库：category=%s kinds=%s length=%s",
            record.category,
            ",".join(secret_kinds),
            len(record.content),
        )
        raise ApiError(
            ErrorCode.PARAM_INVALID, "记忆内容包含敏感信息，已拒绝写入", http_status=400
        )
    if cleaned_content != record.content:
        record.content = cleaned_content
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
    memory_id = await _aexecute(sql, params, want_id=True)
    await _sync_agent_memory_vector(
        user_id=record.user_id,
        agent_id=record.agent_id,
        memory_id=memory_id,
        content=record.content,
        chroma_id=record.vector_id,
    )
    return memory_id


async def get_agent_memory(
    *,
    user_id: int,
    agent_id: int,
    memory_id: int,
    include_deleted: bool = False,
    include_expired: bool = False,
) -> Optional[dict[str, Any]]:
    """按主键读取**属主范围**内的一条私有长期记忆（未命中返回 ``None``）。

    默认过滤软删除项与**已过期项**（``valid_until`` 早于当前时刻即不再复用）；
    内部「更新后重读」等需要看到过期行的路径显式传 ``include_expired=True``。
    """
    sql = (
        f"SELECT {_SELECT_COLUMNS} FROM agent_memories "
        "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id"
    )
    params: dict[str, Any] = {
        "memory_id": memory_id,
        "user_id": user_id,
        "agent_id": agent_id,
    }
    if not include_deleted:
        sql += " AND is_deleted = 0"
    if not include_expired:
        sql += " AND (valid_until IS NULL OR valid_until > :now)"
        params["now"] = _now_str()
    return await _afetch_one(sql, params)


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
    return await _afetch_all(sql, params)


async def read_agent_memory(
    *,
    owner_user_id: int,
    memory_id: int,
    requester_user_id: int,
    requester_agent_id: int,
    requester_workspace_id: Optional[int] = None,
    fields: Optional[list[str]] = None,
    include_deleted: bool = False,
    include_expired: bool = False,
) -> Optional[dict[str, Any]]:
    """跨 Agent 读取私有长期记忆，**强制 ACL 校验**（条目级 + 字段级）。

    - 条目级未授权 → 抛 ``MemoryAccessDeniedError``（**程序拒绝**，非提示词约束）；
    - 字段级：返回前按 ACL 裁剪；若显式请求了未授权字段 → 抛 ``MemoryAccessDeniedError``；
    - 记录不存在 → 返回 ``None``；
    - 默认过滤软删除项与**已过期项**（``include_expired=True`` 才可读到过期行）。
    """
    sql = f"SELECT {_SELECT_COLUMNS} FROM agent_memories WHERE id = :memory_id AND user_id = :user_id"
    params: dict[str, Any] = {"memory_id": memory_id, "user_id": owner_user_id}
    if not include_deleted:
        sql += " AND is_deleted = 0"
    if not include_expired:
        sql += " AND (valid_until IS NULL OR valid_until > :now)"
        params["now"] = _now_str()
    row = await _afetch_one(sql, params)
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
                user_id=user_id, agent_id=agent_id, memory_id=memory_id,
                include_expired=True,
            )
            if current is None:
                raise ApiError(ErrorCode.NOT_FOUND, "记忆不存在", http_status=404)
            expected = int(current["version"])

        params["expected_version"] = expected
        params["updated_at"] = _now_str()
        rowcount = await _aexecute(sql, params)
        if rowcount > 0:
            updated = await get_agent_memory(
                user_id=user_id, agent_id=agent_id, memory_id=memory_id,
                include_expired=True,
            )
            if updated is None:  # pragma: no cover - 更新后必存在
                raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500)
            content = str(updated.get("content") or "")
            if content and ("content" in changes or not updated.get("vector_id")):
                await _sync_agent_memory_vector(
                    user_id=user_id,
                    agent_id=agent_id,
                    memory_id=memory_id,
                    content=content,
                    chroma_id=updated.get("vector_id"),
                )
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
    删除成功后同步清理 Chroma 向量（**fail-soft**，不影响删除本身）。
    """
    conditions = "id = :memory_id AND user_id = :user_id"
    params: dict[str, Any] = {"memory_id": memory_id, "user_id": user_id}
    if agent_id is not None:
        conditions += " AND agent_id = :agent_id"
        params["agent_id"] = agent_id

    existing = await _afetch_one(
        f"SELECT vector_id, agent_id FROM agent_memories WHERE {conditions}", params
    )
    vector_id = (existing or {}).get("vector_id")
    owner_agent_id = (existing or {}).get("agent_id") or agent_id

    if hard:
        sql = f"DELETE FROM agent_memories WHERE {conditions}"
        await _aexecute(sql, params)
        await _drop_agent_memory_vector(
            user_id=user_id,
            memory_id=memory_id,
            vector_id=vector_id,
            agent_id=owner_agent_id,
        )
        return

    sql = (
        "UPDATE agent_memories SET is_deleted = 1, version = version + 1, "
        f"updated_at = :updated_at WHERE {conditions}"
    )
    params["updated_at"] = _now_str()
    await _aexecute(sql, params)
    await _drop_agent_memory_vector(
        user_id=user_id,
        memory_id=memory_id,
        vector_id=vector_id,
        agent_id=owner_agent_id,
    )


# ---------------------------------------------------------------------------
# 记忆提取（LLM）→ 写私有长期
# ---------------------------------------------------------------------------

# 记忆抽取提示词已拆到 app/core/prompts/memory_extract.py；此处重导出，导入面不变。


#: 记忆敏感信息模式（R-09；保守启发式，命中即**整条丢弃**）。
#: 类别名为稳定英文标识，仅用于审计日志/测试，**日志不写匹配正文**。
_MEMORY_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}")),
    ("authorization", re.compile(r"(?i)\bauthorization\b\s*[:=：]\s*\S{4,}")),
    ("api_key", re.compile(r"\bsk-[A-Za-z0-9_-]{8,}")),
    ("api_key", re.compile(r"\bAKIA[0-9A-Z]{12,}")),
    ("api_key", re.compile(r"\bgh[psu]_[A-Za-z0-9]{16,}")),
    ("api_key", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}")),
    (
        "password",
        re.compile(
            r"(?i)(?:\bpassword\b|\bpasswd\b|\bpwd\b|密码|口令)"
            r"\s*(?:是|为|[:=：])\s*\S{4,}"
        ),
    ),
    (
        "secret",
        re.compile(
            r"(?i)(?:\bapi[_-]?key\b|\baccess[_-]?key\b|\bsecret\b|\btoken\b|"
            r"密钥|秘钥|私钥|令牌|凭据|凭证)\s*(?:是|为|[:=：])\s*\S{4,}"
        ),
    ),
    # 18 位居民身份证号（含出生日期段校验，降低误伤普通长数字）
    (
        "id_card",
        re.compile(
            r"(?<![0-9A-Za-z])[1-8]\d{5}(?:18|19|20)\d{2}"
            r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])"
        ),
    ),
    # 16-19 位银行卡号（允许 4 位分组空格/连字符）
    ("bank_card", re.compile(r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)")),
)


def scrub_memory_content(text: str) -> tuple[str, tuple[str, ...]]:
    """扫描并擦除记忆内容中的敏感信息（纯函数，R-09 记忆治理）。

    返回 ``(脱敏后文本, 命中的敏感类别)``：

    - 类别为稳定英文标识（``bearer`` / ``authorization`` / ``api_key`` / ``jwt`` /
      ``password`` / ``secret`` / ``id_card`` / ``bank_card``），仅用于审计与测试；
    - 返回值**不含**任何匹配正文，日志只能记录类别与长度；
    - 命中非空时调用方必须**整条丢弃**（不得落库）；``脱敏后文本`` 仅作纵深兜底。
    """
    if not text:
        return "", ()

    kinds: list[str] = []
    for kind, pattern in _MEMORY_SECRET_PATTERNS:
        # 18 位身份证号同时满足 16-19 位数字，命中身份证后不再重复记银行卡
        if kind == "bank_card" and "id_card" in kinds:
            continue
        if kind not in kinds and pattern.search(text):
            kinds.append(kind)

    cleaned = _redact_secrets(text)
    for kind, pattern in _MEMORY_SECRET_PATTERNS:
        cleaned = pattern.sub(f"<redacted:{kind}>", cleaned)
    return cleaned, tuple(kinds)


def _memory_dedupe_key(text: str) -> str:
    """去重键：压缩空白 + 大小写归一（仅用于判重，不改变落库原文）。"""
    return re.sub(r"\s+", " ", text).strip().casefold()


def _govern_memory_text(
    raw: Any,
    *,
    scope: str,
    category: str,
    max_chars: Optional[int] = MEMORY_EXTRACT_MAX_CHARS,
) -> Optional[str]:
    """抽取/落库前的统一治理：去空白 → 敏感扫描（命中整条丢弃并审计）→ 截断。

    - 审计日志**只记** ``scope/category/kinds/length``，绝不记录正文；
    - 空内容返回 ``None``；
    - ``max_chars`` 为 ``None`` 时不截断（供 ``write_agent_memory`` 保持原行为）。
    """
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        return None
    cleaned, kinds = scrub_memory_content(text)
    if kinds:
        logger.warning(
            "记忆内容命中敏感信息，整条丢弃：scope=%s category=%s kinds=%s length=%s",
            scope,
            category,
            ",".join(kinds),
            len(text),
        )
        return None
    if max_chars is not None and len(cleaned) > max_chars:
        truncated = cleaned[:max_chars].rstrip()
        logger.info(
            "记忆内容超长已截断：scope=%s category=%s length=%s kept=%s",
            scope,
            category,
            len(text),
            len(truncated),
        )
        cleaned = truncated
    return cleaned or None


def _parse_extract_json(raw: str) -> list[dict[str, Any]]:
    """解析 LLM 返回的 JSON 数组（容忍 ```json 代码块与前后噪声）。"""
    return _parse_extract_payload(raw)[0]


def _parse_extract_payload(raw: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """解析抽取结果，返回 ``(私有条目, 共享条目)``。

    - 主路径：``{"private": [...], "shared": [...]}`` —— 一次 LLM 调用同时产出两类；
    - 兼容路径：纯数组（旧提示词 / 模型未按对象输出）按**私有**条目处理。
    """
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    text = text.strip()
    if not text:
        return [], []

    parsed: Any
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        starts = [pos for pos in (text.find("["), text.find("{")) if pos != -1]
        if not starts:
            return [], []
        start = min(starts)
        end = text.rfind("]" if text[start] == "[" else "}")
        if end <= start:
            return [], []
        try:
            parsed = json.loads(text[start : end + 1])
        except (TypeError, ValueError):
            return [], []

    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)], []
    if isinstance(parsed, dict):
        private = parsed.get("private")
        shared = parsed.get("shared")
        return (
            [item for item in private if isinstance(item, dict)]
            if isinstance(private, list)
            else [],
            [item for item in shared if isinstance(item, dict)]
            if isinstance(shared, list)
            else [],
        )
    return [], []


async def _extract_payload_items(
    conversation: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """**一次** LLM 调用抽取两类记忆，返回 ``(私有条目, 共享条目)``（不落库）。

    LLM 失败或输出不可解析时**降级为两个空列表**（不阻塞主链路，M1-B 同类兜底原则）。
    """
    if not conversation:
        return [], []

    from app.core import llm  # 局部导入：便于单测 monkeypatch app.core.llm.build_chat_model

    dialogue = "\n".join(
        f"{item.get('role', 'unknown')}: {item.get('content', '')}" for item in conversation
    )
    try:
        model = llm.build_chat_model("chat", temperature=0.2)
        response = await model.ainvoke(_build_extract_prompt(dialogue))
    except Exception as exc:  # noqa: BLE001 - LLM 失败降级，不回显堆栈
        logger.warning("记忆提取失败，降级为空结果：%s", type(exc).__name__)
        return [], []

    content = getattr(response, "content", None)
    raw = content if isinstance(content, str) else str(content or "")
    return _parse_extract_payload(raw)


def _build_agent_records(
    *,
    user_id: int,
    agent_id: int,
    workspace_id: Optional[int],
    items: Sequence[dict[str, Any]],
) -> list[AgentMemoryRecord]:
    """把 LLM 的私有条目转成 ``AgentMemoryRecord``。

    R-09 治理：非法分类/空内容丢弃；敏感信息（密钥/密码/token/身份证/银行卡）整条丢弃
    并审计（只记类别/长度）；单条截断到 :data:`MEMORY_EXTRACT_MAX_CHARS`；
    同批重复内容去重；最多保留 :data:`MEMORY_EXTRACT_MAX_ITEMS` 条。
    """
    records: list[AgentMemoryRecord] = []
    seen: set[str] = set()
    for item in items:
        if len(records) >= MEMORY_EXTRACT_MAX_ITEMS:
            logger.info(
                "私有记忆抽取超过条数上限，截断：limit=%s", MEMORY_EXTRACT_MAX_ITEMS
            )
            break
        category = item.get("category")
        if category not in AGENT_MEMORY_CATEGORIES:
            continue
        text = _govern_memory_text(
            item.get("content"), scope="private", category=str(category)
        )
        if not text:
            continue
        key = _memory_dedupe_key(text)
        if key in seen:
            logger.info("私有记忆抽取命中重复内容，已去重：category=%s", category)
            continue
        seen.add(key)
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


def _build_shared_items(items: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    """把 LLM 的共享条目转成回调载荷（分类必须落在 ``GLOBAL_MEMORY_CATEGORIES``）。

    R-09 治理与私有侧一致：敏感信息整条丢弃并审计、单条截断、空/重复去重、
    每批最多 :data:`MEMORY_EXTRACT_MAX_ITEMS` 条。``review_status`` 由
    ``_store_shared_memories`` 统一补为 ``pending``（R-09J 迁移列）。
    """
    shared: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if len(shared) >= MEMORY_EXTRACT_MAX_ITEMS:
            logger.info(
                "共享记忆抽取超过条数上限，截断：limit=%s", MEMORY_EXTRACT_MAX_ITEMS
            )
            break
        category = item.get("category")
        if category not in GLOBAL_MEMORY_CATEGORIES:
            continue
        text = _govern_memory_text(
            item.get("content"), scope="shared", category=str(category)
        )
        if not text:
            continue
        key = _memory_dedupe_key(text)
        if key in seen:
            logger.info("共享记忆抽取命中重复内容，已去重：category=%s", category)
            continue
        seen.add(key)
        shared.append({"category": str(category), "content": text})
    return shared


async def extract_memories(
    *,
    user_id: int,
    agent_id: int,
    conversation: list[dict[str, Any]],
    workspace_id: Optional[int] = None,
) -> list[AgentMemoryRecord]:
    """用 LLM 从对话中抽取**私有**长期记忆（返回记录，**不落库**）。

    与 ``extract_and_store_memories`` 共用同一套提示词与解析；本函数只取私有那一半，
    共享长期记忆经 ``/api/v1/callback/memories`` 回调 Java 落库，不在此处写入。
    """
    private_items, _ = await _extract_payload_items(conversation)
    return _build_agent_records(
        user_id=user_id, agent_id=agent_id, workspace_id=workspace_id, items=private_items
    )


async def extract_and_store_memories(
    *,
    user_id: int,
    agent_id: int,
    conversation: list[dict[str, Any]],
    workspace_id: Optional[int] = None,
    acl: Optional[dict[str, Any]] = None,
) -> list[int]:
    """一次 LLM 抽取 → 私有**直连写** ``agent_memories`` + 共享经回调写 ``global_memories``。

    - 私有：直连 ``agent_memories``（表 14），写入时同步建向量索引；
    - 共享：**不直写** ``global_memories``（架构决策记录 §5 铁律 1），改经
      ``POST /api/v1/callback/memories`` 由 Java 落库，再用其回传的 id 建向量索引；
      共享侧任一步失败都**只记日志**，不影响私有记忆与对话主链路。

    返回**私有**长期记忆 id 列表（共享记忆 id 只进日志）。
    """
    private_items, shared_items = await _extract_payload_items(conversation)
    ids: list[int] = []
    for record in _build_agent_records(
        user_id=user_id, agent_id=agent_id, workspace_id=workspace_id, items=private_items
    ):
        if acl is not None and record.acl is None:
            record.acl = acl
        try:
            ids.append(await write_agent_memory(record))
        except Exception as exc:  # noqa: BLE001 - 单条失败 fail-soft，不影响主链路
            logger.error(
                "私有长期记忆写入失败（跳过本条）：category=%s type=%s",
                record.category,
                type(exc).__name__,
            )
            continue
    shared = _build_shared_items(shared_items)
    if shared:
        await _store_shared_memories(user_id=user_id, agent_id=agent_id, items=shared)
    return ids


async def _store_shared_memories(
    *, user_id: int, agent_id: int, items: Sequence[dict[str, str]]
) -> list[int]:
    """把共享长期记忆经 Java 回调落库（**不再**在此建向量索引）。

    AI 抽取的共享记忆固定 ``review_status=pending``；pending 内容未审核，**不得**
    进入 Chroma。审核通过后由 Java 生命周期动作写同步箱，worker 再调用内部
    ``vector-sync`` 端点建索引（CLC-R1 / R1-A）。

    返回成功落库并拿到 id 的条目对应的 ``global_memories.id`` 列表。

    ``agent_id`` 是 Java 侧核验归属的真源（P5/R8，Backlog B7）：全局记忆没有 task 上下文，
    Java 按它反查 ``agents.user_id``，请求体里的 ``user_id`` 只做一致性断言。

    R-09：落库前再次 scrub（直接调用本函数也受保护），命中整条丢弃并审计。
    """
    if not items:
        return []

    from app.services.java_callback import get_java_callback_client  # noqa: WPS433

    client = get_java_callback_client()
    memory_ids: list[int] = []
    for item in items:
        category = str(item.get("category") or "")
        content = _govern_memory_text(
            item.get("content"), scope="shared", category=category
        )
        if not content:
            continue
        try:
            response = await client.report_memory(
                {
                    "user_id": user_id,
                    "agent_id": agent_id,
                    "category": category,
                    "content": content,
                    "review_status": item.get("review_status")
                    or MEMORY_REVIEW_STATUS_PENDING,
                }
            )
        except Exception as exc:  # noqa: BLE001 - 共享记忆失败不影响私有与主链路
            logger.error(
                "共享长期记忆回调失败（跳过本条）：category=%s type=%s",
                item.get("category"),
                type(exc).__name__,
            )
            continue

        raw_id = (response or {}).get("data")
        try:
            memory_id = int(raw_id) if raw_id is not None else 0
        except (TypeError, ValueError):
            memory_id = 0
        if memory_id <= 0:
            logger.warning(
                "共享长期记忆回调未回传 memory_id，跳过索引：category=%s",
                item.get("category"),
            )
            continue

        memory_ids.append(memory_id)
        # pending 不建向量：审核通过后由 Java 同步箱 worker 驱动 vector-sync。
    if memory_ids:
        logger.info("共享长期记忆提取落库（待审核）：user_id=%s 新增 %s 条", user_id, len(memory_ids))
    return memory_ids


# ---------------------------------------------------------------------------
# 向量索引元数据（memory_vectors）+ Chroma 同步 —— T29（P3 Wave 1）
#
# D38 / P3落地设计 §3.2「Chroma 单主」：向量本体只存在 ChromaDB，
# ``memory_vectors`` 只存元数据（不双写、不同事务）；MySQL 成功而 Chroma
# 失败时记忆仍在，只是「搜不到」，由 ``reindex_agent_memories`` 反查补偿。
# ---------------------------------------------------------------------------

_MEMORY_VECTOR_INSERT_SQL = (
    "INSERT INTO memory_vectors ("
    "user_id, memory_type, source_id, agent_id, chroma_id, collection_name, "
    "embedding_model, content_preview, source_version, is_deleted, created_at, updated_at) VALUES ("
    ":user_id, :memory_type, :source_id, :agent_id, :chroma_id, :collection_name, "
    ":embedding_model, :content_preview, :source_version, 0, :created_at, :updated_at)"
)

_MEMORY_VECTOR_UPDATE_SQL = (
    "UPDATE memory_vectors SET user_id = :user_id, memory_type = :memory_type, "
    "source_id = :source_id, agent_id = :agent_id, collection_name = :collection_name, "
    "embedding_model = :embedding_model, content_preview = :content_preview, "
    "source_version = :source_version, is_deleted = 0, updated_at = :updated_at "
    "WHERE chroma_id = :chroma_id"
)

#: ``chroma_id`` 上有 UNIQUE 键，冲突即更新（幂等；schema.sql 表 15）
_MEMORY_VECTOR_UPSERT_SQL = _MEMORY_VECTOR_INSERT_SQL + (
    " ON DUPLICATE KEY UPDATE user_id = VALUES(user_id), "
    "memory_type = VALUES(memory_type), source_id = VALUES(source_id), "
    "agent_id = VALUES(agent_id), collection_name = VALUES(collection_name), "
    "embedding_model = VALUES(embedding_model), content_preview = VALUES(content_preview), "
    "source_version = GREATEST(source_version, VALUES(source_version)), "
    "is_deleted = 0, updated_at = VALUES(updated_at)"
)

#: ``content_preview`` 列宽（VARCHAR(200)）
_CONTENT_PREVIEW_LEN = 200


def _agent_memory_chroma_id(memory_id: int) -> str:
    """私有长期记忆的 ``chroma_id`` 约定（全局唯一，便于回查）。"""
    return f"agent_memory:{memory_id}"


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
    source_version: int = 0,
) -> int:
    """在 ``memory_vectors`` 写入（或幂等更新）向量索引元数据，返回其主键 id。

    - ``chroma_id`` 命中 UNIQUE 键时走 ``ON DUPLICATE KEY UPDATE``（重建索引幂等）；
    - SQLite（测试替身）不支持该语法，退化为「先查后插/改」，语义等价；
    - **只写元数据**，向量本体在 ChromaDB（P3落地设计 §3.2）。
    """
    if memory_type not in MEMORY_VECTOR_TYPES:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"不支持的记忆类型：{memory_type}",
            http_status=400,
        )
    if not chroma_id:
        raise ApiError(ErrorCode.PARAM_INVALID, "chroma_id 不能为空", http_status=400)
    if not collection_name:
        raise ApiError(ErrorCode.PARAM_INVALID, "collection_name 不能为空", http_status=400)

    now = _now_str()
    preview = (content_preview or "").strip()[:_CONTENT_PREVIEW_LEN] or None
    params: dict[str, Any] = {
        "user_id": user_id,
        "memory_type": memory_type,
        "source_id": source_id,
        "agent_id": agent_id,
        "chroma_id": chroma_id,
        "collection_name": collection_name,
        "embedding_model": embedding_model,
        "content_preview": preview,
        "source_version": max(0, int(source_version)),
        "created_at": now,
        "updated_at": now,
    }

    if get_engine().dialect.name == "mysql":
        await _aexecute(_MEMORY_VECTOR_UPSERT_SQL, params)
    else:
        existing = await _afetch_one(
            "SELECT id, source_version FROM memory_vectors WHERE chroma_id = :chroma_id",
            {"chroma_id": chroma_id},
        )
        if existing:
            # 与 MySQL 的 GREATEST 对齐：旧版本不得覆盖更高 source_version。
            params["source_version"] = max(
                int(existing.get("source_version") or 0), int(params["source_version"])
            )
            await _aexecute(_MEMORY_VECTOR_UPDATE_SQL, params)
        else:
            await _aexecute(_MEMORY_VECTOR_INSERT_SQL, params)

    row = await _afetch_one(
        "SELECT id FROM memory_vectors WHERE chroma_id = :chroma_id",
        {"chroma_id": chroma_id},
    )
    if row is None:  # pragma: no cover - 写入后必存在
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500)
    return int(row["id"])


async def _sync_agent_memory_vector(
    *,
    user_id: int,
    agent_id: int,
    memory_id: int,
    content: str,
    chroma_id: Optional[str] = None,
) -> None:
    """把一条私有长期记忆同步进 Chroma + ``memory_vectors``，并回写 ``vector_id``。

    **fail-soft**：记忆行此时已落库，索引失败只记 ``logger.error``，
    绝不把「记忆没保存」报给调用方（P3落地设计 §3.2）。
    """
    try:
        from app.services import vector_store

        vector_id = chroma_id or _agent_memory_chroma_id(memory_id)
        collection_name = vector_store.agent_collection_name(user_id, agent_id)
        vector_store.upsert_memory(
            collection_name=collection_name,
            vector_id=vector_id,
            document=content,
            memory_type="agent_memory",
            metadata={"user_id": user_id, "agent_id": agent_id, "source_id": memory_id},
        )
        await record_vector_index(
            user_id=user_id,
            memory_type="agent_memory",
            source_id=memory_id,
            chroma_id=vector_id,
            collection_name=collection_name,
            embedding_model=settings.bailian_embedding_model,
            agent_id=agent_id,
            content_preview=content,
        )
        await _aexecute(
            "UPDATE agent_memories SET vector_id = :vector_id "
            "WHERE id = :memory_id AND user_id = :user_id",
            {"vector_id": vector_id, "memory_id": memory_id, "user_id": user_id},
        )
    except Exception as exc:  # noqa: BLE001 - 索引失败不得影响记忆写入
        logger.error(
            "私有长期记忆向量索引失败（记忆已落库，可用 reindex_agent_memories 补偿）："
            "memory_id=%s type=%s",
            memory_id,
            type(exc).__name__,
        )


async def _drop_agent_memory_vector(
    *,
    user_id: int,
    memory_id: int,
    vector_id: Optional[str],
    agent_id: Optional[int],
) -> None:
    """删除记忆时同步清理 Chroma 向量并把 ``memory_vectors`` 标记为已删（fail-soft）。"""
    try:
        from app.services import vector_store

        chroma_id = vector_id or _agent_memory_chroma_id(memory_id)
        collection_name: Optional[str] = None
        if agent_id is not None:
            collection_name = vector_store.agent_collection_name(user_id, agent_id)
        else:
            row = await _afetch_one(
                "SELECT collection_name FROM memory_vectors WHERE chroma_id = :chroma_id",
                {"chroma_id": chroma_id},
            )
            collection_name = (row or {}).get("collection_name")
        if collection_name:
            vector_store.delete_vector(
                collection_name=str(collection_name), vector_id=chroma_id
            )
        await _aexecute(
            "UPDATE memory_vectors SET is_deleted = 1, updated_at = :updated_at "
            "WHERE chroma_id = :chroma_id",
            {"updated_at": _now_str(), "chroma_id": chroma_id},
        )
    except Exception as exc:  # noqa: BLE001 - 记忆已删除，索引清理失败只记日志
        logger.error(
            "私有长期记忆向量清理失败（记忆已删除）：memory_id=%s type=%s",
            memory_id,
            type(exc).__name__,
        )


async def search_agent_memories(
    user_id: int,
    agent_id: int,
    query: str,
    memory_types: Sequence[str] = ("agent_memory",),
    top_k: int = 5,
    ranking_variant: str = "baseline",
) -> list[dict[str, Any]]:
    """在一个 Agent 的 collection 内做**语义检索**（T29 动作④）。

    - **必须**显式给 ``memory_types``：不带类型过滤会让对话摘要污染事实召回
      （P3落地设计 §3.2 硬约束），空列表直接拒；
    - Chroma 不可用**抛错**，**禁止**降级成关键词匹配（会静默给出错误结果）；
    - 命中后按 ``chroma_id`` 回查 ``memory_vectors``，再回查 ``agent_memories``，
      只返回**未删除**的记忆；``global_memory`` 不在 Agent collection 内，直接拒。
    - ``ranking_variant``（LA-06，additive）：``baseline`` 保持旧行为（默认）；
      ``utility`` 取更宽候选池后按 ``rank_candidates`` 用效用分重排再取 top_k。
    """
    text = (query or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "语义检索需要非空查询文本", http_status=400)
    if top_k <= 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "top_k 必须为正整数", http_status=400)
    variant = str(ranking_variant or "baseline").strip().lower()
    if variant not in ("baseline", "utility"):
        raise ApiError(ErrorCode.PARAM_INVALID, "ranking_variant 只能是 baseline 或 utility", http_status=400)
    types = tuple(memory_types or ())
    if not types:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "检索必须显式指定 memory_types（避免对话摘要污染事实召回）",
            http_status=400,
        )
    unknown = [name for name in types if name not in MEMORY_VECTOR_TYPES]
    if unknown:
        raise ApiError(
            ErrorCode.PARAM_INVALID, f"不支持的记忆类型：{unknown}", http_status=400
        )
    if "global_memory" in types:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "共享长期记忆不在 Agent collection 内，请勿在此检索",
            http_status=400,
        )

    from app.services import vector_store

    collection_name = vector_store.agent_collection_name(user_id, agent_id)
    candidate_k = max(top_k * 3, top_k) if variant == "utility" else top_k
    try:
        raw = vector_store.query_similar(
            collection_name=collection_name,
            memory_types=types,
            query_text=text,
            n_results=candidate_k,
        )
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - Chroma 异常必须显式上报
        logger.error("语义检索失败（Chroma 不可用）：%s", type(exc).__name__)
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"语义检索不可用（Chroma）：{type(exc).__name__}",
            http_status=500,
        ) from exc

    ids = (raw.get("ids") or [[]])[0]
    documents = (raw.get("documents") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]

    hits: list[dict[str, Any]] = []
    for index, chroma_id in enumerate(ids):
        row = await _afetch_one(
            "SELECT memory_type, source_id, agent_id, is_deleted FROM memory_vectors "
            "WHERE chroma_id = :chroma_id AND user_id = :user_id",
            {"chroma_id": chroma_id, "user_id": user_id},
        )
        if row is None or int(row.get("is_deleted") or 0):
            continue
        document = documents[index] if index < len(documents) else ""
        hit: dict[str, Any] = {
            "chroma_id": chroma_id,
            "memory_type": row.get("memory_type"),
            "source_id": int(row.get("source_id") or 0),
            "agent_id": row.get("agent_id"),
            "collection_name": collection_name,
            "distance": distances[index] if index < len(distances) else None,
            "content": document,
            "memory": None,
        }
        if hit["memory_type"] == "agent_memory":
            memory = await get_agent_memory(
                user_id=user_id,
                agent_id=agent_id,
                memory_id=int(hit["source_id"]),
            )
            if memory is None:
                continue
            hit["memory"] = memory
            hit["content"] = memory["content"]
        hits.append(hit)
    if variant == "utility" and hits:
        await _attach_agent_utility_scores(user_id, agent_id, hits)
        hits = learning_rules.rank_candidates(
            hits,
            lambda_util=float(getattr(settings, "memory_utility_lambda", 0.25)),
        )[:top_k]
    return hits


async def _attach_agent_utility_scores(
    user_id: int, agent_id: int, hits: list[dict[str, Any]]
) -> None:
    """为命中的私有记忆附加效用量（LA-06 重排用；缺失按冷启动 0.5 处理）。"""
    for hit in hits:
        if hit.get("memory_type") != "agent_memory":
            continue
        source_id = int(hit.get("source_id") or 0)
        if source_id <= 0:
            continue
        row = await _afetch_one(
            "SELECT utility_score, confidence, verified FROM agent_memories "
            "WHERE id = :memory_id AND user_id = :user_id AND agent_id = :agent_id",
            {"memory_id": source_id, "user_id": user_id, "agent_id": agent_id},
        )
        if not row:
            continue
        try:
            hit["utility_score"] = float(row.get("utility_score"))
        except (TypeError, ValueError):
            hit["utility_score"] = learning_rules.DEFAULT_UTILITY
        hit["confidence"] = row.get("confidence")
        hit["verified"] = bool(row.get("verified"))


async def reindex_agent_memories(user_id: int, agent_id: int) -> dict[str, Any]:
    """按 ``agent_memories`` 反查缺失向量并**批量补建**（T29 动作⑤，补偿入口）。

    返回 ``{"indexed": n, "skipped": m, "collection_name": ...}``。
    与写入路径相反：这里**不** fail-soft —— 补偿任务必须知道失败。
    """
    from app.services import vector_store

    collection_name = vector_store.agent_collection_name(user_id, agent_id)
    memories = await list_agent_memories(user_id=user_id, agent_id=agent_id)
    if not memories:
        return {"indexed": 0, "skipped": 0, "collection_name": collection_name}

    rows = await _afetch_all(
        "SELECT source_id, is_deleted FROM memory_vectors "
        "WHERE user_id = :user_id AND agent_id = :agent_id AND memory_type = :memory_type",
        {"user_id": user_id, "agent_id": agent_id, "memory_type": "agent_memory"},
    )
    indexed_ids = {
        int(row["source_id"]) for row in rows if not int(row.get("is_deleted") or 0)
    }
    pending = [memory for memory in memories if int(memory["id"]) not in indexed_ids]

    batch_size = max(1, int(settings.bailian_embedding_batch))
    indexed = 0
    for start in range(0, len(pending), batch_size):
        chunk = pending[start : start + batch_size]
        vector_store.upsert_memories_batch(
            collection_name=collection_name,
            items=[
                (
                    _agent_memory_chroma_id(int(memory["id"])),
                    str(memory["content"]),
                    "agent_memory",
                )
                for memory in chunk
            ],
            metadata=[
                {"user_id": user_id, "agent_id": agent_id, "source_id": int(memory["id"])}
                for memory in chunk
            ],
        )
        for memory in chunk:
            memory_id = int(memory["id"])
            chroma_id = _agent_memory_chroma_id(memory_id)
            await record_vector_index(
                user_id=user_id,
                memory_type="agent_memory",
                source_id=memory_id,
                chroma_id=chroma_id,
                collection_name=collection_name,
                embedding_model=settings.bailian_embedding_model,
                agent_id=agent_id,
                content_preview=str(memory["content"]),
            )
            await _aexecute(
                "UPDATE agent_memories SET vector_id = :vector_id "
                "WHERE id = :memory_id AND user_id = :user_id",
                {"vector_id": chroma_id, "memory_id": memory_id, "user_id": user_id},
            )
            indexed += 1

    return {
        "indexed": indexed,
        "skipped": len(memories) - indexed,
        "collection_name": collection_name,
    }


# ---------------------------------------------------------------------------
# 共享长期记忆（global_memories）向量化 —— 与私有同构，但**边界不同**
#
# 铁律 1：``global_memories`` 的写入归属 Java，Python 不直连该表（架构决策记录 §5）。
# 因此：
# - 写路径用 Java 回调回传的 ``memory_id`` 作 ``source_id``，只写 Chroma + memory_vectors；
# - 补偿路径无法反查原表，只能以 ``memory_vectors`` 已登记的行为准，
#   先核验 Chroma 是否真有向量、缺了才补（因此重复调用幂等）。
# ---------------------------------------------------------------------------


def _global_memory_chroma_id(memory_id: int) -> str:
    """共享长期记忆的 ``chroma_id`` 约定（与私有的 ``agent_memory:`` 前缀区分）。"""
    return f"global_memory:{memory_id}"


async def index_global_memory(
    *,
    user_id: int,
    memory_id: int,
    content: str,
    category: Optional[str] = None,
    chroma_id: Optional[str] = None,
) -> None:
    """把一条共享长期记忆同步进 Chroma + ``memory_vectors``（**fail-soft**）。

    与 ``_sync_agent_memory_vector`` 的两点差异：

    - collection 是 ``user_{user_id}_global``，``agent_id`` 恒为 ``None``；
    - **不回写** ``global_memories.vector_id`` —— 该表属 Java 侧，Python 不直连。

    记忆此时已由 Java 落库，索引失败只记 ``logger.error``，可用
    ``reindex_global_memories`` 补偿。
    """
    try:
        from app.services import vector_store

        vector_id = chroma_id or _global_memory_chroma_id(memory_id)
        collection_name = vector_store.global_collection_name(user_id)
        await record_vector_index(
            user_id=user_id,
            memory_type="global_memory",
            source_id=memory_id,
            chroma_id=vector_id,
            collection_name=collection_name,
            embedding_model=settings.bailian_embedding_model,
            agent_id=None,
            content_preview=content,
        )
        metadata: dict[str, Any] = {"user_id": user_id, "source_id": memory_id}
        if category:
            metadata["category"] = category
        vector_store.upsert_memory(
            collection_name=collection_name,
            vector_id=vector_id,
            document=content,
            memory_type="global_memory",
            metadata=metadata,
        )
    except Exception as exc:  # noqa: BLE001 - 索引失败不得影响记忆写入
        logger.error(
            "共享长期记忆向量索引失败（记忆已落库，可用 reindex_global_memories 补偿）："
            "memory_id=%s type=%s",
            memory_id,
            type(exc).__name__,
        )


#: Java 共享记忆权威回读端点（CLC-R1 / R1-A，01 §3.1）。
_JAVA_RESOLVE_PATH = "/api/v1/callback/memories/global/resolve"

#: resolver 单批上限（契约冻结 32）。
_RESOLVE_BATCH_SIZE = 32

#: resolver 超时（秒）：安全查询必须快速失败，不沿用回调的重试。
_RESOLVE_TIMEOUT = 3.0

#: 最近一次共享召回使用的来源：chroma / java / java_verify_error。
#: 说明：``memory_recalled`` 事件 payload 由 orchestrator 组装，本模块只暴露该标记，
#: 事件新增 ``java_verify_error`` 枚举需要 Integration Lane 接入（本卡不改 orchestrator）。
_LAST_SHARED_RECALL_SOURCE = "chroma"


def get_last_shared_recall_source() -> str:
    """返回最近一次 ``search_global_memories`` 的来源标记（不含正文）。"""
    return _LAST_SHARED_RECALL_SOURCE


def _as_int(value: Any) -> Optional[int]:
    """宽松转 int；非法/缺失返回 ``None``（不把未知当 0）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def _resolve_global_memories_authority(
    user_id: int, memory_ids: Sequence[int]
) -> dict[int, dict[str, Any]]:
    """调用 Java 权威回读，返回 ``{memory_id: item}``（未命中的 ID 不在结果中）。

    Java 不可用、超时、非 2xx、协议异常一律抛错，由调用方 fail-closed（不得回退 Chroma 正文）。
    单批最多 32 个 ID；超过则分批请求后合并。
    """
    normalized = sorted({int(mid) for mid in memory_ids if _as_int(mid) and int(mid) > 0})
    if not normalized:
        return {}

    try:
        internal_key = settings.require_internal_callback_key()
    except RuntimeError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500
        ) from exc

    from app.core.http import internal_async_client

    resolved: dict[int, dict[str, Any]] = {}
    headers = {
        "X-Internal-Key": internal_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    async with internal_async_client(
        base_url=settings.java_api_base_url.rstrip("/"),
        timeout=_RESOLVE_TIMEOUT,
        headers=headers,
    ) as client:
        for start in range(0, len(normalized), _RESOLVE_BATCH_SIZE):
            chunk = normalized[start : start + _RESOLVE_BATCH_SIZE]
            response = await client.post(
                _JAVA_RESOLVE_PATH,
                json={"user_id": int(user_id), "memory_ids": chunk},
            )
            if response.status_code != 200:
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR,
                    f"共享记忆权威回读失败（HTTP {response.status_code}）",
                    http_status=502,
                )
            try:
                body = response.json()
            except ValueError as exc:
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR, "共享记忆权威回读响应非 JSON", http_status=502
                ) from exc
            if not isinstance(body, dict) or _as_int(body.get("code")) != ErrorCode.SUCCESS:
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR, "共享记忆权威回读业务码非成功", http_status=502
                )
            data = body.get("data")
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise ApiError(
                    ErrorCode.INTERNAL_ERROR, "共享记忆权威回读响应缺少 items", http_status=502
                )
            for item in items:
                if not isinstance(item, dict):
                    raise ApiError(
                        ErrorCode.INTERNAL_ERROR, "共享记忆权威回读条目格式非法", http_status=502
                    )
                memory_id = _as_int(item.get("memory_id"))
                version = _as_int(item.get("version"))
                content = item.get("content")
                if memory_id is None or memory_id <= 0 or version is None or not isinstance(content, str):
                    raise ApiError(
                        ErrorCode.INTERNAL_ERROR, "共享记忆权威回读条目字段缺失", http_status=502
                    )
                resolved[memory_id] = {
                    "memory_id": memory_id,
                    "category": item.get("category"),
                    "content": content,
                    "version": version,
                    "valid_until": item.get("valid_until"),
                    # LA-1 additive：Java 权威回读附带效用字段（旧后端缺省为 None）
                    "utility_score": item.get("utility_score"),
                    "confidence": item.get("confidence"),
                    "verified": item.get("verified"),
                }
    return resolved


#: 向量同步单条正文上限（契约冻结：超限拒绝，不截断冒充完整）。
_GLOBAL_VECTOR_SYNC_MAX_CONTENT = 2000


async def sync_global_memory_vector(
    *,
    user_id: int,
    memory_id: int,
    action: str,
    content_version: int,
    content: Optional[str] = None,
    category: Optional[str] = None,
) -> dict[str, Any]:
    """把一条共享记忆的当前状态同步到 Chroma + ``memory_vectors``（CLC-R1 / R1-A）。

    - ``upsert``：正文必填且 ≤2000 字符；写 ``memory_vectors.source_version`` 与 Chroma
      （metadata 含 ``memory_type=global_memory`` / ``user_id`` / ``source_id`` / ``source_version``）；
    - ``delete``：删除 Chroma 向量并把 ``memory_vectors.is_deleted=1``；
    - 以 ``memory_vectors.source_version`` 做单调校验：入参版本更低 → ``stale``，不覆盖高版本；
    - 同版本重复调用幂等（不产生第二条 ``memory_vectors`` 行）；
    - 任何存储/Chroma 失败都显式抛出，**不静默成功**。

    返回 ``{applied, reason, source_version, chroma_id}``（与契约 MemoryVectorSyncData 一致）。
    """
    if action not in ("upsert", "delete"):
        raise ApiError(ErrorCode.PARAM_INVALID, "action 只能是 upsert/delete", http_status=400)
    if int(user_id) <= 0 or int(memory_id) <= 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "user_id/memory_id 必须是正整数", http_status=400)
    if int(content_version) < 1:
        raise ApiError(ErrorCode.PARAM_INVALID, "content_version 必须 ≥1", http_status=400)
    if action == "upsert":
        if content is None or not str(content).strip():
            raise ApiError(ErrorCode.PARAM_INVALID, "upsert 必须带非空 content", http_status=400)
        if len(content) > _GLOBAL_VECTOR_SYNC_MAX_CONTENT:
            raise ApiError(
                ErrorCode.PARAM_INVALID,
                f"content 超过 {_GLOBAL_VECTOR_SYNC_MAX_CONTENT} 字符，拒绝同步",
                http_status=400,
            )
    elif content not in (None, ""):
        raise ApiError(ErrorCode.PARAM_INVALID, "delete 不允许携带 content", http_status=400)

    from app.services import vector_store

    chroma_id = _global_memory_chroma_id(int(memory_id))
    row = await _afetch_one(
        "SELECT source_version, is_deleted, collection_name FROM memory_vectors "
        "WHERE chroma_id = :chroma_id AND user_id = :user_id",
        {"chroma_id": chroma_id, "user_id": int(user_id)},
    )
    current_version = int((row or {}).get("source_version") or 0)
    if int(content_version) < current_version:
        return {
            "applied": False,
            "reason": "stale",
            "source_version": current_version,
            "chroma_id": None,
        }

    collection_name = (
        str((row or {}).get("collection_name") or "").strip()
        or vector_store.global_collection_name(int(user_id))
    )

    if action == "delete":
        vector_store.delete_vector(collection_name=collection_name, vector_id=chroma_id)
        await _aexecute(
            "UPDATE memory_vectors SET is_deleted = 1, source_version = :source_version, "
            "updated_at = :updated_at WHERE chroma_id = :chroma_id AND user_id = :user_id",
            {
                "source_version": int(content_version),
                "updated_at": _now_str(),
                "chroma_id": chroma_id,
                "user_id": int(user_id),
            },
        )
        return {
            "applied": True,
            "reason": None,
            "source_version": int(content_version) if row is not None else 0,
            "chroma_id": None,
        }

    await record_vector_index(
        user_id=int(user_id),
        memory_type="global_memory",
        source_id=int(memory_id),
        chroma_id=chroma_id,
        collection_name=collection_name,
        embedding_model=settings.bailian_embedding_model,
        agent_id=None,
        content_preview=str(content),
        source_version=int(content_version),
    )
    metadata: dict[str, Any] = {
        "user_id": int(user_id),
        "source_id": int(memory_id),
        "source_version": int(content_version),
    }
    if category:
        metadata["category"] = category
    vector_store.upsert_memory(
        collection_name=collection_name,
        vector_id=chroma_id,
        document=str(content),
        memory_type="global_memory",
        metadata=metadata,
    )
    return {
        "applied": True,
        "reason": None,
        "source_version": int(content_version),
        "chroma_id": chroma_id,
    }


async def search_global_memories(
    user_id: int,
    query: str,
    top_k: int = 5,
    ranking_variant: str = "baseline",
) -> list[dict[str, Any]]:
    """在用户的共享 collection 内做**语义检索**，并回读 Java 权威状态。

    步骤（CLC-R1 / R1-A，01 §3.2）：

    1. Chroma 取 ``top_k`` 候选，按 ``memory_vectors`` 做 user / is_deleted 过滤；
    2. 收集唯一 ``source_id``，调用 Java ``/api/v1/callback/memories/global/resolve``；
    3. 只保留 Java 返回的 ID，正文**覆盖**为 Java 返回内容（不信任 Chroma 正文）；
    4. Java 不可用/超时/非 2xx → 本次共享召回返回空列表并记录结构化 WARN
       （user_id / candidate_count / error_class，不记正文），**绝不**降级使用 Chroma 正文。

    ``memory`` 字段恒为 ``None``：共享记忆内容归属 Java（铁律 1）；
    命中项新增 ``memory_version`` / ``authority="java"``。
    ``ranking_variant="utility"``（LA-06，additive）按 Java 回读的效用分重排。
    """
    global _LAST_SHARED_RECALL_SOURCE

    text = (query or "").strip()
    if not text:
        raise ApiError(ErrorCode.PARAM_INVALID, "语义检索需要非空查询文本", http_status=400)
    if top_k <= 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "top_k 必须为正整数", http_status=400)
    variant = str(ranking_variant or "baseline").strip().lower()
    if variant not in ("baseline", "utility"):
        raise ApiError(ErrorCode.PARAM_INVALID, "ranking_variant 只能是 baseline 或 utility", http_status=400)

    from app.services import vector_store

    collection_name = vector_store.global_collection_name(user_id)
    candidate_k = max(top_k * 3, top_k) if variant == "utility" else top_k
    try:
        raw = vector_store.query_similar(
            collection_name=collection_name,
            memory_types=("global_memory",),
            query_text=text,
            n_results=candidate_k,
        )
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - Chroma 异常必须显式上报
        logger.error("共享记忆语义检索失败（Chroma 不可用）：%s", type(exc).__name__)
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"语义检索不可用（Chroma）：{type(exc).__name__}",
            http_status=500,
        ) from exc

    ids = (raw.get("ids") or [[]])[0]
    documents = (raw.get("documents") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]

    candidates: list[dict[str, Any]] = []
    for index, chroma_id in enumerate(ids):
        row = await _afetch_one(
            "SELECT memory_type, source_id, is_deleted FROM memory_vectors "
            "WHERE chroma_id = :chroma_id AND user_id = :user_id",
            {"chroma_id": chroma_id, "user_id": user_id},
        )
        if row is None or int(row.get("is_deleted") or 0):
            continue
        source_id = int(row.get("source_id") or 0)
        if source_id <= 0:
            continue
        candidates.append(
            {
                "chroma_id": chroma_id,
                "memory_type": row.get("memory_type"),
                "source_id": source_id,
                "agent_id": None,
                "collection_name": collection_name,
                "distance": distances[index] if index < len(distances) else None,
                # 仅作候选占位；命中后必须被 Java 权威正文覆盖。
                "content": documents[index] if index < len(documents) else "",
                "memory": None,
            }
        )

    if not candidates:
        _LAST_SHARED_RECALL_SOURCE = "chroma"
        return []

    try:
        resolved = await _resolve_global_memories_authority(
            user_id, sorted({hit["source_id"] for hit in candidates})
        )
    except Exception as exc:  # noqa: BLE001 - resolver 失败 fail-closed
        _LAST_SHARED_RECALL_SOURCE = "java_verify_error"
        logger.warning(
            "共享记忆权威回读失败，本次共享召回返回空：user_id=%s candidate_count=%s error_class=%s",
            user_id,
            len(candidates),
            type(exc).__name__,
        )
        return []

    _LAST_SHARED_RECALL_SOURCE = "java"
    verified: list[dict[str, Any]] = []
    for hit in candidates:
        item = resolved.get(int(hit["source_id"]))
        if item is None:
            continue
        hit["content"] = item["content"]
        hit["memory_version"] = item["version"]
        hit["valid_until"] = item.get("valid_until")
        hit["category"] = item.get("category")
        hit["authority"] = "java"
        if item.get("utility_score") is not None:
            hit["utility_score"] = item.get("utility_score")
        verified.append(hit)
    if variant == "utility" and verified:
        verified = learning_rules.rank_candidates(
            verified,
            lambda_util=float(getattr(settings, "memory_utility_lambda", 0.25)),
        )[:top_k]
    return verified


# ---------------------------------------------------------------------------
# 混合检索（LA-2 / LA-07）：Chroma 向量 + MySQL FULLTEXT ngram + RRF
# ---------------------------------------------------------------------------

#: Java 共享记忆词面检索端点（LA-2 / LA-07）。
_JAVA_GLOBAL_SEARCH_PATH = "/api/v1/callback/memories/global/search"

#: 混合检索两路候选上限（§6.4：各取 top 20）
HYBRID_CANDIDATE_TOP_K = 20

#: RRF 参数初始值（§6.4，配置项）
HYBRID_RRF_K = 60
HYBRID_RRF_WEIGHTS: dict[str, float] = {"vector": 1.0, "fts": 0.8}

#: 最近一次混合检索诊断（只含模式/降级枚举/计数；不含正文）
_LAST_HYBRID_DIAGNOSTIC: dict[str, Any] = {}


def get_last_hybrid_diagnostic() -> dict[str, Any]:
    """返回最近一次混合检索诊断（测试/排障用；不含记忆正文）。"""
    return dict(_LAST_HYBRID_DIAGNOSTIC)


def _set_hybrid_diagnostic(**values: Any) -> None:
    _LAST_HYBRID_DIAGNOSTIC.clear()
    _LAST_HYBRID_DIAGNOSTIC.update(values)


def _hybrid_hit_key(hit: Mapping[str, Any]) -> str:
    return f"{hit.get('memory_type') or 'memory'}:{hit.get('source_id')}"


async def _search_agent_memories_fts(
    user_id: int,
    agent_id: int,
    query: str,
    *,
    top_k: int = HYBRID_CANDIDATE_TOP_K,
) -> list[dict[str, Any]]:
    """私有记忆 FULLTEXT ngram 词面检索（LA-07）。

    失败（索引缺失/MySQL 不可用/ngram 未配置）一律显式上抛，由混合层标记降级，
    不得伪装成完整结果。
    """
    text = (query or "").strip()
    if not text:
        return []
    limit = max(1, min(int(top_k), HYBRID_CANDIDATE_TOP_K))
    rows = await _afetch_all(
        "SELECT id, user_id, agent_id, workspace_id, category, content, source, vector_id, "
        "expiry_type, is_deleted, version, confidence, verified, valid_until, acl, "
        "created_at, updated_at, utility_score, "
        "MATCH(content) AGAINST (:query IN NATURAL LANGUAGE MODE) AS score "
        "FROM agent_memories "
        "WHERE user_id = :user_id AND agent_id = :agent_id AND is_deleted = 0 "
        "AND (valid_until IS NULL OR valid_until > :now) "
        "AND MATCH(content) AGAINST (:query IN NATURAL LANGUAGE MODE) "
        "ORDER BY score DESC, id DESC LIMIT :limit",
        {
            "query": text,
            "user_id": int(user_id),
            "agent_id": int(agent_id),
            "now": _now_str(),
            "limit": limit,
        },
    )
    hits: list[dict[str, Any]] = []
    for row in rows:
        content = str(row.get("content") or "")
        memory = get_agent_memory_row(row)
        hits.append(
            {
                "chroma_id": row.get("vector_id"),
                "memory_type": "agent_memory",
                "source_id": int(row.get("id") or 0),
                "agent_id": int(agent_id),
                "collection_name": "",
                "distance": None,
                "content": content,
                "memory": memory,
                "retrieval": "fts",
                "fts_score": float(row.get("score") or 0.0),
            }
        )
    return hits


def get_agent_memory_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """把 SQL 行规整为与 ``get_agent_memory`` 同构的私有记忆字典（供渲染/反馈取 id）。"""
    memory = dict(row)
    memory["acl"] = _parse_acl(memory.get("acl"))
    if memory.get("verified") is not None:
        memory["verified"] = int(memory["verified"])
    if memory.get("is_deleted") is not None:
        memory["is_deleted"] = int(memory["is_deleted"])
    return memory


async def _search_global_memories_fts(
    user_id: int,
    query: str,
    *,
    top_k: int = HYBRID_CANDIDATE_TOP_K,
) -> list[dict[str, Any]]:
    """共享记忆 FULLTEXT 词面检索：经 Java 内部端点，正文只取 Java 权威值。"""
    text = (query or "").strip()
    if not text:
        return []
    limit = max(1, min(int(top_k), HYBRID_CANDIDATE_TOP_K))
    try:
        internal_key = settings.require_internal_callback_key()
    except RuntimeError as exc:
        raise ApiError(ErrorCode.INTERNAL_ERROR, "服务器内部错误", http_status=500) from exc

    from app.core.http import internal_async_client

    headers = {
        "X-Internal-Key": internal_key,
        "Accept": "application/json",
    }
    async with internal_async_client(
        base_url=settings.java_api_base_url.rstrip("/"),
        timeout=_RESOLVE_TIMEOUT,
        headers=headers,
    ) as client:
        response = await client.get(
            _JAVA_GLOBAL_SEARCH_PATH,
            params={"user_id": int(user_id), "q": text, "top_k": limit},
        )
    if response.status_code != 200:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            f"共享记忆词面检索失败（HTTP {response.status_code}）",
            http_status=502,
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR, "共享记忆词面检索响应非 JSON", http_status=502
        ) from exc
    if not isinstance(body, dict) or _as_int(body.get("code")) != ErrorCode.SUCCESS:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR, "共享记忆词面检索业务码非成功", http_status=502
        )
    data = body.get("data")
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ApiError(
            ErrorCode.INTERNAL_ERROR, "共享记忆词面检索响应缺少 items", http_status=502
        )
    from app.services import vector_store

    collection_name = vector_store.global_collection_name(user_id)
    hits: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        memory_id = _as_int(item.get("memory_id"))
        content = item.get("content")
        if memory_id is None or memory_id <= 0 or not isinstance(content, str):
            continue
        hit: dict[str, Any] = {
            "chroma_id": None,
            "memory_type": "global_memory",
            "source_id": memory_id,
            "agent_id": None,
            "collection_name": collection_name,
            "distance": None,
            "content": content,
            "memory": None,
            "authority": "java",
            "memory_version": _as_int(item.get("version")) or 0,
            "valid_until": item.get("valid_until"),
            "category": item.get("category"),
            "retrieval": "fts",
            "fts_score": float(item.get("score") or 0.0),
            "fts_rank": _as_int(item.get("rank")) or 0,
        }
        if item.get("utility_score") is not None:
            hit["utility_score"] = item.get("utility_score")
        hits.append(hit)
    return hits


def _hybrid_mode() -> str:
    mode = str(getattr(settings, "memory_hybrid_mode", "shadow") or "shadow").lower()
    if mode not in ("off", "shadow", "enforce"):
        mode = "shadow"
    # LA-15 自动降级：Java 作业写入的运行时覆盖为 shadow 时，enforce 立即按 shadow 行为（注入基线）
    if mode == "enforce":
        try:
            if learning.get_runtime_override().get("hybrid_mode") == "shadow":
                return "shadow"
        except Exception:  # noqa: BLE001 - 覆盖读取失败不影响原配置
            pass
    return mode


def _relations_route_enabled() -> bool:
    """LA-13 可选图谱第 3 路开关（默认 off → 零调用零行为变化）。"""
    return bool(getattr(settings, "memory_relations_enabled", False))


async def _expand_relation_hits(
    *,
    user_id: int,
    agent_id: int,
    scope: str,
    seed_hits: Sequence[Mapping[str, Any]],
    top_k: int,
) -> list[dict[str, Any]]:
    """LA-13：经 Java ``memory-relations/expand`` 做 1 跳扩展并组装为检索 hit。

    - 只把向量/FTS 已命中的记忆 ID 作为种子；Python 不直连 ``memory_relations``；
    - 私有候选回读 ``agent_memories`` 当前行；共享候选经 Java 权威回读取正文；
    - 失败一律显式上抛，由混合流水线降级并记录诊断（不得伪装成完整结果）。
    """
    from app.services.java_callback import get_java_callback_client  # noqa: WPS433

    seed_items: list[dict[str, Any]] = []
    seed_keys: set[tuple[str, int]] = set()
    for hit in seed_hits:
        memory_type = str(hit.get("memory_type") or "")
        source_id = _as_int(hit.get("source_id"))
        if memory_type not in ("agent_memory", "global_memory") or source_id is None or source_id <= 0:
            continue
        key = (memory_type, source_id)
        if key in seed_keys:
            continue
        seed_keys.add(key)
        seed_items.append({"memory_type": memory_type, "memory_id": source_id})
    if not seed_items:
        return []
    limit = max(1, min(int(top_k or 0) or 1, HYBRID_CANDIDATE_TOP_K))
    response = await get_java_callback_client().expand_memory_relations(
        {
            "user_id": int(user_id),
            "agent_id": int(agent_id),
            "seeds": seed_items[:HYBRID_CANDIDATE_TOP_K],
            "memory_type_filter": "agent_memory" if scope == "agent" else "global_memory",
            "top_k": limit,
        }
    )
    data = (response or {}).get("data") if isinstance(response, Mapping) else None
    if not isinstance(data, Mapping):
        raise ApiError(ErrorCode.INTERNAL_ERROR, "记忆关系扩展响应缺失 data", http_status=502)
    if data.get("disabled"):
        return []
    candidates = data.get("candidates")
    if not isinstance(candidates, list):
        raise ApiError(ErrorCode.INTERNAL_ERROR, "记忆关系扩展响应缺少 candidates", http_status=502)

    parsed_candidates: list[tuple[str, int, float]] = []
    for entry in candidates:
        if not isinstance(entry, Mapping):
            continue
        memory_type = str(entry.get("memory_type") or "")
        memory_id = _as_int(entry.get("memory_id"))
        if memory_type not in ("agent_memory", "global_memory") or memory_id is None or memory_id <= 0:
            continue
        expected_type = "agent_memory" if scope == "agent" else "global_memory"
        if memory_type != expected_type:
            continue
        if (memory_type, memory_id) in seed_keys:
            continue
        try:
            score = float(entry.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        parsed_candidates.append((memory_type, memory_id, score))
    if not parsed_candidates:
        return []

    hits: list[dict[str, Any]] = []
    if scope == "agent":
        ids = [memory_id for _, memory_id, _ in parsed_candidates][: limit]
        params: dict[str, Any] = {
            "user_id": int(user_id),
            "agent_id": int(agent_id),
            "now": _now_str(),
        }
        placeholders: list[str] = []
        for idx, memory_id in enumerate(ids):
            name = f"rel_id_{idx}"
            params[name] = int(memory_id)
            placeholders.append(f":{name}")
        rows = await _afetch_all(
            "SELECT id, user_id, agent_id, workspace_id, category, content, source, vector_id, "
            "expiry_type, is_deleted, version, confidence, verified, valid_until, acl, "
            "created_at, updated_at, utility_score FROM agent_memories "
            "WHERE user_id = :user_id AND agent_id = :agent_id AND is_deleted = 0 "
            "AND (valid_until IS NULL OR valid_until > :now) "
            f"AND id IN ({', '.join(placeholders)})",
            params,
        )
        by_id = {int(row.get("id") or 0): row for row in rows}
        for _, memory_id, score in parsed_candidates:
            row = by_id.get(memory_id)
            if not row:
                continue
            hits.append(
                {
                    "chroma_id": row.get("vector_id"),
                    "memory_type": "agent_memory",
                    "source_id": memory_id,
                    "agent_id": int(agent_id),
                    "collection_name": "",
                    "distance": None,
                    "content": str(row.get("content") or ""),
                    "memory": get_agent_memory_row(row),
                    "retrieval": "relations",
                    "relation_score": score,
                }
            )
            if len(hits) >= limit:
                break
        return hits

    ids = [memory_id for _, memory_id, _ in parsed_candidates][: limit]
    resolved = await _resolve_global_memories_authority(user_id, ids)
    from app.services import vector_store  # noqa: WPS433

    collection_name = vector_store.global_collection_name(user_id)
    for _, memory_id, score in parsed_candidates:
        item = resolved.get(memory_id)
        if not item:
            continue
        hits.append(
            {
                "chroma_id": None,
                "memory_type": "global_memory",
                "source_id": memory_id,
                "agent_id": None,
                "collection_name": collection_name,
                "distance": None,
                "content": str(item.get("content") or ""),
                "memory": None,
                "authority": "java",
                "memory_version": _as_int(item.get("version")) or 0,
                "valid_until": item.get("valid_until"),
                "category": item.get("category"),
                "retrieval": "relations",
                "relation_score": score,
            }
        )
        if len(hits) >= limit:
            break
    return hits


def _fuse_and_rank_hybrid(
    vector_hits: Sequence[Mapping[str, Any]],
    fts_hits: Sequence[Mapping[str, Any]],
    *,
    top_k: int,
    lambda_util: float,
    relation_hits: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """RRF 融合候选，再叠加效用因子排序（§6.4）。

    LA-13：``relation_hits`` 非空时作为第 3 路（权重 ``memory_relations_route_weight``，
    默认 0.5）参与同一 RRF；为空时输出与两路完全一致。
    """
    routes: dict[str, list[Mapping[str, Any]]] = {
        "vector": list(vector_hits),
        "fts": list(fts_hits),
    }
    weights = dict(HYBRID_RRF_WEIGHTS)
    if relation_hits:
        routes["relations"] = list(relation_hits)
        try:
            raw_weight = float(getattr(settings, "memory_relations_route_weight", 0.5))
        except (TypeError, ValueError):
            raw_weight = 0.5
        weights["relations"] = max(0.0, min(1.0, raw_weight if raw_weight > 0 else 0.5))
    fused = learning_rules.rrf_fuse(
        routes,
        k=HYBRID_RRF_K,
        weights=weights,
        key_fn=_hybrid_hit_key,
    )
    if not fused:
        return []
    fts_by_key = {_hybrid_hit_key(hit): hit for hit in fts_hits}
    vector_by_key = {_hybrid_hit_key(hit): hit for hit in vector_hits}
    relation_by_key = {_hybrid_hit_key(hit): hit for hit in relation_hits}
    max_score = max(float(entry["rrf_score"]) for entry in fused) or 1.0
    candidates: list[dict[str, Any]] = []
    for entry in fused:
        key = str(entry["key"])
        base = dict(entry["item"]) if isinstance(entry["item"], Mapping) else {}
        # 合并各路元数据：缺失字段补齐（正文仍以向量/Java 权威值为先）
        for source_hit in (
            fts_by_key.get(key),
            vector_by_key.get(key),
            relation_by_key.get(key),
        ):
            if not source_hit:
                continue
            for field, value in source_hit.items():
                if base.get(field) is None and value is not None:
                    base[field] = value
        base["rrf_score"] = float(entry["rrf_score"])
        base["ranks"] = dict(entry["ranks"])
        base["sources"] = list(entry["sources"])
        base["retrieval"] = "hybrid"
        base["relevance"] = max(0.0, min(1.0, float(entry["rrf_score"]) / max_score))
        candidates.append(base)
    ranked = learning_rules.rank_candidates(candidates, lambda_util=lambda_util)
    return ranked[: max(1, int(top_k))]


async def _run_agent_hybrid_pipeline(
    user_id: int,
    agent_id: int,
    query: str,
    *,
    top_k: int,
    ranking_variant: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    vector_error: Optional[Exception] = None
    fts_error: Optional[Exception] = None
    vector_hits: list[Mapping[str, Any]] = []
    fts_hits: list[Mapping[str, Any]] = []
    try:
        vector_hits = list(
            await search_agent_memories(
                user_id,
                agent_id,
                query,
                top_k=max(HYBRID_CANDIDATE_TOP_K, top_k),
                ranking_variant=ranking_variant,
            )
        )
    except Exception as exc:  # noqa: BLE001 - 混合层降级必须可观测
        vector_error = exc
    try:
        fts_hits = await _search_agent_memories_fts(
            user_id, agent_id, query, top_k=HYBRID_CANDIDATE_TOP_K
        )
    except Exception as exc:  # noqa: BLE001
        fts_error = exc
    if vector_error is not None and fts_error is not None:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "混合检索不可用（向量与 FTS 两路均失败）",
            http_status=500,
        ) from vector_error
    degraded: Optional[str] = None
    if vector_error is not None:
        degraded = "vector_unavailable"
    elif fts_error is not None:
        degraded = "fts_unavailable"
    if degraded:
        logger.warning(
            "记忆混合检索降级：agent_id=%s degraded=%s vector_count=%s fts_count=%s error=%s",
            agent_id,
            degraded,
            len(vector_hits),
            len(fts_hits),
            type(fts_error or vector_error).__name__,
        )
    relation_hits: list[Mapping[str, Any]] = []
    relation_degraded: Optional[str] = None
    if _relations_route_enabled():
        try:
            relation_hits = list(
                await _expand_relation_hits(
                    user_id=user_id,
                    agent_id=agent_id,
                    scope="agent",
                    seed_hits=[*vector_hits, *fts_hits],
                    top_k=int(getattr(settings, "memory_relations_top_k", 20) or 20),
                )
            )
        except Exception as exc:  # noqa: BLE001 - 第 3 路失败只降级该路，不影响两路主结果
            relation_degraded = "relations_unavailable"
            logger.warning(
                "记忆关系扩展降级（agent）：agent_id=%s error=%s",
                agent_id,
                type(exc).__name__,
            )
    hits = _fuse_and_rank_hybrid(
        vector_hits,
        fts_hits,
        top_k=top_k,
        lambda_util=float(getattr(settings, "memory_utility_lambda", 0.25)),
        relation_hits=relation_hits,
    )
    if hits and any(h.get("memory_type") == "agent_memory" for h in hits):
        await _attach_agent_utility_scores(user_id, agent_id, hits)
        hits = learning_rules.rank_candidates(
            hits,
            lambda_util=float(getattr(settings, "memory_utility_lambda", 0.25)),
        )[: max(1, int(top_k))]
    diagnostic = {
        "mode": _hybrid_mode(),
        "scope": "agent",
        "degraded": degraded,
        "vector_count": len(vector_hits),
        "fts_count": len(fts_hits),
        "relations_count": len(relation_hits),
        "relation_degraded": relation_degraded,
    }
    return hits, diagnostic


async def search_agent_memories_hybrid(
    user_id: int,
    agent_id: int,
    query: str,
    memory_types: Sequence[str] = ("agent_memory",),
    top_k: int = 5,
    ranking_variant: str = "baseline",
) -> list[dict[str, Any]]:
    """私有长期记忆混合检索（LA-2 / LA-07）。

    - ``memory_fts_enabled=false`` 或 ``memory_hybrid_mode=off`` → 纯向量（旧行为）；
    - ``shadow``：计算混合排序用于诊断，但**注入仍返回向量基线**（不改注入内容）；
    - ``enforce``：返回 RRF + 效用重排结果；
    - 任一路不可用 → ``degraded`` 枚举 + 只用另一路；两路皆不可用 → 抛错。
    """
    if not bool(getattr(settings, "memory_fts_enabled", False)):
        return await search_agent_memories(
            user_id, agent_id, query, memory_types, top_k, ranking_variant
        )
    mode = _hybrid_mode()
    if mode == "off":
        _set_hybrid_diagnostic(mode="off", scope="agent", degraded=None)
        return await search_agent_memories(
            user_id, agent_id, query, memory_types, top_k, ranking_variant
        )
    if mode == "shadow":
        baseline = await search_agent_memories(
            user_id, agent_id, query, memory_types, top_k, ranking_variant
        )
        try:
            hybrid_hits, diagnostic = await _run_agent_hybrid_pipeline(
                user_id,
                agent_id,
                query,
                top_k=top_k,
                ranking_variant=ranking_variant,
            )
            diagnostic.update(
                mode="shadow",
                injected="vector_baseline",
                order_changed=[h.get("source_id") for h in baseline]
                != [h.get("source_id") for h in hybrid_hits],
            )
            _set_hybrid_diagnostic(**diagnostic)
            logger.info(
                "记忆混合检索影子对比：agent_id=%s degraded=%s vector=%s fts=%s injected=baseline order_changed=%s",
                agent_id,
                diagnostic.get("degraded"),
                diagnostic.get("vector_count"),
                diagnostic.get("fts_count"),
                diagnostic.get("order_changed"),
            )
        except Exception as exc:  # noqa: BLE001 - shadow 失败不影响基线注入
            _set_hybrid_diagnostic(
                mode="shadow", scope="agent", degraded="shadow_failed",
                error_class=type(exc).__name__,
            )
            logger.warning(
                "记忆混合检索影子对比失败（不影响基线注入）：agent_id=%s error=%s",
                agent_id,
                type(exc).__name__,
            )
        return baseline
    hits, diagnostic = await _run_agent_hybrid_pipeline(
        user_id,
        agent_id,
        query,
        top_k=top_k,
        ranking_variant=ranking_variant,
    )
    _set_hybrid_diagnostic(**diagnostic)
    return hits


async def _run_global_hybrid_pipeline(
    user_id: int,
    query: str,
    *,
    top_k: int,
    ranking_variant: str,
    agent_id: Optional[int] = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    vector_error: Optional[Exception] = None
    fts_error: Optional[Exception] = None
    vector_hits: list[Mapping[str, Any]] = []
    fts_hits: list[Mapping[str, Any]] = []
    try:
        vector_hits = list(
            await search_global_memories(
                user_id,
                query,
                top_k=max(HYBRID_CANDIDATE_TOP_K, top_k),
                ranking_variant=ranking_variant,
            )
        )
    except Exception as exc:  # noqa: BLE001
        vector_error = exc
    try:
        fts_hits = await _search_global_memories_fts(
            user_id, query, top_k=HYBRID_CANDIDATE_TOP_K
        )
    except Exception as exc:  # noqa: BLE001
        fts_error = exc
    if vector_error is not None and fts_error is not None:
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "共享记忆混合检索不可用（向量与 FTS 两路均失败）",
            http_status=500,
        ) from vector_error
    degraded: Optional[str] = None
    if vector_error is not None:
        degraded = "vector_unavailable"
    elif fts_error is not None:
        degraded = "fts_unavailable"
    if degraded:
        logger.warning(
            "共享记忆混合检索降级：user_id=%s degraded=%s vector_count=%s fts_count=%s error=%s",
            user_id,
            degraded,
            len(vector_hits),
            len(fts_hits),
            type(fts_error or vector_error).__name__,
        )
    relation_hits: list[Mapping[str, Any]] = []
    relation_degraded: Optional[str] = None
    if _relations_route_enabled() and agent_id is not None and int(agent_id) > 0:
        try:
            relation_hits = list(
                await _expand_relation_hits(
                    user_id=user_id,
                    agent_id=int(agent_id),
                    scope="global",
                    seed_hits=[*vector_hits, *fts_hits],
                    top_k=int(getattr(settings, "memory_relations_top_k", 20) or 20),
                )
            )
        except Exception as exc:  # noqa: BLE001 - 第 3 路失败只降级该路
            relation_degraded = "relations_unavailable"
            logger.warning(
                "记忆关系扩展降级（global）：user_id=%s error=%s",
                user_id,
                type(exc).__name__,
            )
    hits = _fuse_and_rank_hybrid(
        vector_hits,
        fts_hits,
        top_k=top_k,
        lambda_util=float(getattr(settings, "memory_utility_lambda", 0.25)),
        relation_hits=relation_hits,
    )
    diagnostic = {
        "mode": _hybrid_mode(),
        "scope": "global",
        "degraded": degraded,
        "vector_count": len(vector_hits),
        "fts_count": len(fts_hits),
        "relations_count": len(relation_hits),
        "relation_degraded": relation_degraded,
    }
    return hits, diagnostic


async def search_global_memories_hybrid(
    user_id: int,
    query: str,
    top_k: int = 5,
    ranking_variant: str = "baseline",
    *,
    agent_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """共享长期记忆混合检索（LA-2 / LA-07）；语义与私有版本一致。

    共享正文只取 Java 权威回读（resolve/search 两路返回的 content 均为 Java 当前值），
    FTS 路不可回退使用 Chroma 正文。
    """
    if not bool(getattr(settings, "memory_fts_enabled", False)):
        return await search_global_memories(user_id, query, top_k, ranking_variant)
    mode = _hybrid_mode()
    if mode == "off":
        _set_hybrid_diagnostic(mode="off", scope="global", degraded=None)
        return await search_global_memories(user_id, query, top_k, ranking_variant)
    if mode == "shadow":
        baseline = await search_global_memories(
            user_id, query, top_k, ranking_variant
        )
        try:
            hybrid_hits, diagnostic = await _run_global_hybrid_pipeline(
                user_id,
                query,
                top_k=top_k,
                ranking_variant=ranking_variant,
                agent_id=agent_id,
            )
            diagnostic.update(
                mode="shadow",
                injected="vector_baseline",
                order_changed=[h.get("source_id") for h in baseline]
                != [h.get("source_id") for h in hybrid_hits],
            )
            _set_hybrid_diagnostic(**diagnostic)
        except Exception as exc:  # noqa: BLE001 - shadow 失败不影响基线注入
            _set_hybrid_diagnostic(
                mode="shadow", scope="global", degraded="shadow_failed",
                error_class=type(exc).__name__,
            )
            logger.warning(
                "共享记忆混合检索影子对比失败（不影响基线注入）：user_id=%s error=%s",
                user_id,
                type(exc).__name__,
            )
        return baseline
    hits, diagnostic = await _run_global_hybrid_pipeline(
        user_id,
        query,
        top_k=top_k,
        ranking_variant=ranking_variant,
        agent_id=agent_id,
    )
    _set_hybrid_diagnostic(**diagnostic)
    return hits


async def reindex_global_memories(
    user_id: int,
    *,
    items: Optional[Sequence[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """按 ``memory_vectors`` 登记反查缺失向量并补建（共享侧补偿入口，**不** fail-soft）。

    - 不传 ``items``：只核验已登记行在 Chroma 里是否真有向量，缺了才用
      ``content_preview``（≤200 字）重灌，返回 ``degraded=True`` ——
      Python 不能直连 ``global_memories`` 取全文（铁律 1）；
    - 传 ``items``（``{"id"|"memory_id", "content", "category"}``）：用**全文**重建，
      用于整条索引丢失或 ``memory_vectors`` 行也不存在的情形，``degraded=False``。
      仍需先按 ``chroma_id`` 核验 Chroma 里是否已有向量，只补缺失项 —— 否则重复调用
      会反复重灌并把 ``indexed`` 报成非 0（幂等要求：第二次 ``indexed=0``）。

    返回 ``{"indexed", "skipped", "collection_name", "degraded"}``；
    ``skipped`` 恒为「已存在向量而被跳过」的条数（非法入参不计入）。
    """
    from app.services import vector_store

    collection_name = vector_store.global_collection_name(user_id)
    batch_size = max(1, int(settings.bailian_embedding_batch))

    candidates: list[dict[str, Any]] = []
    if items is not None:
        for item in items:
            raw_id = item.get("id", item.get("memory_id"))
            try:
                memory_id = int(raw_id) if raw_id is not None else 0
            except (TypeError, ValueError):
                memory_id = 0
            content = str(item.get("content") or "").strip()
            if memory_id <= 0 or not content:
                continue
            candidates.append(
                {
                    "memory_id": memory_id,
                    "chroma_id": _global_memory_chroma_id(memory_id),
                    "content": content,
                    "category": item.get("category"),
                }
            )
        existing = vector_store.existing_vector_ids(
            collection_name=collection_name,
            vector_ids=[item["chroma_id"] for item in candidates],
        )
        pending = [item for item in candidates if item["chroma_id"] not in existing]
        degraded = False
    else:
        rows = await _afetch_all(
            "SELECT source_id, chroma_id, content_preview FROM memory_vectors "
            "WHERE user_id = :user_id AND memory_type = :memory_type AND is_deleted = 0",
            {"user_id": user_id, "memory_type": "global_memory"},
        )
        for row in rows:
            content = str(row.get("content_preview") or "").strip()
            if not content:
                continue
            memory_id = int(row["source_id"])
            candidates.append(
                {
                    "memory_id": memory_id,
                    "chroma_id": str(row.get("chroma_id") or _global_memory_chroma_id(memory_id)),
                    "content": content,
                    "category": None,
                }
            )
        existing = vector_store.existing_vector_ids(
            collection_name=collection_name,
            vector_ids=[item["chroma_id"] for item in candidates],
        )
        pending = [item for item in candidates if item["chroma_id"] not in existing]
        degraded = True

    indexed = 0
    for start in range(0, len(pending), batch_size):
        chunk = pending[start : start + batch_size]
        vector_store.upsert_memories_batch(
            collection_name=collection_name,
            items=[
                (item["chroma_id"], item["content"], "global_memory") for item in chunk
            ],
            metadata=[
                (
                    {"user_id": user_id, "source_id": item["memory_id"], "category": item["category"]}
                    if item["category"]
                    else {"user_id": user_id, "source_id": item["memory_id"]}
                )
                for item in chunk
            ],
        )
        for item in chunk:
            await record_vector_index(
                user_id=user_id,
                memory_type="global_memory",
                source_id=item["memory_id"],
                chroma_id=item["chroma_id"],
                collection_name=collection_name,
                embedding_model=settings.bailian_embedding_model,
                agent_id=None,
                content_preview=item["content"],
            )
            indexed += 1

    return {
        "indexed": indexed,
        "skipped": len(candidates) - len(pending),
        "collection_name": collection_name,
        "degraded": degraded,
    }


__all__ = [
    "ACL_ENTRY_SCOPES",
    "AGENT_MEMORY_CATEGORIES",
    "AGENT_MEMORY_EXPIRY_TYPES",
    "GLOBAL_MEMORY_CATEGORIES",
    "MEMORY_CONFIDENCE_LEVELS",
    "MEMORY_EXTRACT_MAX_CHARS",
    "MEMORY_EXTRACT_MAX_ITEMS",
    "MEMORY_REVIEW_STATUS_PENDING",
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
    "get_last_shared_recall_source",
    "index_global_memory",
    "is_field_readable",
    "list_agent_memories",
    "normalize_acl",
    "read_agent_memory",
    "record_vector_index",
    "reindex_agent_memories",
    "reindex_global_memories",
    "scrub_memory_content",
    "search_agent_memories",
    "search_global_memories",
    "sync_global_memory_vector",
    "update_agent_memory",
    "write_agent_memory",
]