"""本文件用途
------------
统一消息模型：多 Agent 间通信的唯一结构化载体，字段逐字对齐
``database/schema.sql`` §8.3 ``agent_messages`` 表（G0 设计 = 真源），
并提供**去重键**（SHA-256，CHAR(64)）与回调载荷转换。

依据契约
--------
- ``database/schema.sql`` §8.3 ``agent_messages``：字段
  ``workspace_id / sender_agent_id / recipient_agent_id / message_type / task_id /
  request_id / dedup_key / purpose / info_scope / body / status / priority /
  token_budget``；``message_type`` 与 ``status`` 枚举见列注释。
- ``contracts/openapi/java-api.yaml`` ``CallbackMessageRequest``（回调请求体，
  其中 ``info_scope`` / ``priority`` 为字符串，见下「类型差异说明」）。
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-D 已知陷阱②：去重键 =
  ``workspace_id+task_id+requester+recipient+type+参数摘要``，
  **不得**把「同两 Agent 的所有请求」一概判重（故必须含参数摘要）。
- ``doc/电子规划/p2/P2-待决策记录.md`` C-2：``dedup_key`` = SHA-256（CHAR(64)）。

主要责任模块
------------
``app/core/comm/hub.py``（8 步流程）、``app/core/comm/guard.py``（去重缓存）。

类型差异说明（上报项，不在本卡修改范围内）
------------------------------------------
``agent_messages`` 表中 ``info_scope`` 为 ``JSON``、``priority`` 为 ``TINYINT``；
而回调契约 ``CallbackMessageRequest`` 将二者定义为 ``string``。
本模型**以 G0 表结构为准**（``info_scope: dict``、``priority: int``），
在 ``to_callback_payload()`` 中转换为契约要求的字符串形态供回调使用。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.ws_events import utc_now_iso8601_ms

# ---------------------------------------------------------------------------
# 枚举（真源：database/schema.sql §8.3 列注释）
# ---------------------------------------------------------------------------

#: 消息类型 —— agent_messages.message_type
MessageType = Literal[
    "info_request",
    "info_response",
    "task_delegate",
    "task_accept",
    "task_reject",
    "progress_report",
    "completion_report",
    "event_notify",
    "error_timeout",
]

#: 通信状态 —— agent_messages.status
MessageStatus = Literal[
    "pending",
    "approved",
    "rejected",
    "forwarded",
    "answered",
    "timeout",
    "error",
]

MESSAGE_TYPES: tuple[str, ...] = (
    "info_request",
    "info_response",
    "task_delegate",
    "task_accept",
    "task_reject",
    "progress_report",
    "completion_report",
    "event_notify",
    "error_timeout",
)

MESSAGE_STATUSES: tuple[str, ...] = (
    "pending",
    "approved",
    "rejected",
    "forwarded",
    "answered",
    "timeout",
    "error",
)

#: 请求类消息（发起通信、需要放行判定）
REQUEST_MESSAGE_TYPES: frozenset[str] = frozenset({"info_request", "task_delegate"})

#: 协议类消息（应答/确认/报告/事件/超时）—— 属既定协议，规则引擎直接放行，无需语义审批
PROTOCOL_MESSAGE_TYPES: frozenset[str] = frozenset(
    {
        "info_response",
        "task_accept",
        "task_reject",
        "progress_report",
        "completion_report",
        "event_notify",
        "error_timeout",
    }
)

#: 单次响应默认 Token 预算（循环与失控兜底）
DEFAULT_TOKEN_BUDGET = 2048


def _canonical_params(params: Optional[dict[str, Any]]) -> str:
    """把请求参数序列化为稳定字符串（键排序、无多余空白），作为「参数摘要」的基础。"""
    if not params:
        return "{}"
    return json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_dedup_key(
    *,
    workspace_id: Optional[int],
    task_id: Optional[int],
    sender_agent_id: int,
    recipient_agent_id: Optional[int],
    message_type: str,
    params: Optional[dict[str, Any]] = None,
) -> str:
    """计算去重键（SHA-256 十六进制，长度 64）。

    组成：``workspace_id + task_id + requester(sender) + recipient + type + 参数摘要``。
    **必须**包含参数摘要，否则「同两 Agent 的任意多次请求」会被误判为重复
    （M1-D 已知陷阱②）。
    """
    canonical = "|".join(
        (
            "" if workspace_id is None else str(workspace_id),
            "" if task_id is None else str(task_id),
            str(sender_agent_id),
            "" if recipient_agent_id is None else str(recipient_agent_id),
            str(message_type),
            _canonical_params(params),
        )
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AgentMessage(BaseModel):
    """Agent 间通信消息（统一消息模型）。

    字段与 ``agent_messages`` 表一一对应；``extra="ignore"`` 以便容忍回调/上游多余字段。
    """

    model_config = ConfigDict(extra="ignore")

    workspace_id: Optional[int] = Field(default=None, description="工作区 ID")
    sender_agent_id: int = Field(description="发送方 Agent ID")
    recipient_agent_id: Optional[int] = Field(default=None, description="接收方 Agent ID（未定/广播可空）")
    message_type: MessageType = Field(description="消息类型")
    task_id: Optional[int] = Field(default=None, description="关联任务 ID")
    request_id: Optional[str] = Field(default=None, description="关联请求 ID（响应关联其请求）")
    dedup_key: Optional[str] = Field(default=None, description="去重键（SHA-256，CHAR(64)）")
    purpose: Optional[str] = Field(default=None, description="请求目的（无明确目的不得进入通信流程）")
    info_scope: Optional[dict[str, Any]] = Field(default=None, description="所需信息范围（结构化）")
    body: Optional[dict[str, Any]] = Field(default=None, description="消息正文/结构化数据")
    status: MessageStatus = Field(default="pending", description="通信状态")
    priority: int = Field(default=0, description="优先级：0=普通 1=高")
    token_budget: Optional[int] = Field(default=None, description="单次响应最大 Token 预算")
    created_at: Optional[str] = Field(default=None, description="创建时间")
    updated_at: Optional[str] = Field(default=None, description="更新时间")

    @field_validator("priority")
    @classmethod
    def _validate_priority(cls, value: int) -> int:
        if value not in (0, 1):
            raise ValueError("priority 只能为 0（普通）或 1（高）")
        return value

    @field_validator("token_budget")
    @classmethod
    def _validate_token_budget(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value <= 0:
            raise ValueError("token_budget 必须为正整数")
        return value

    def ensure_dedup_key(self) -> str:
        """确保去重键存在（缺失则依据本消息字段计算），并写回自身。"""
        if not self.dedup_key:
            self.dedup_key = compute_dedup_key(
                workspace_id=self.workspace_id,
                task_id=self.task_id,
                sender_agent_id=self.sender_agent_id,
                recipient_agent_id=self.recipient_agent_id,
                message_type=self.message_type,
                params=self._dedup_params(),
            )
        return self.dedup_key

    def _dedup_params(self) -> dict[str, Any]:
        """参与去重的「参数摘要」：正文 + 信息范围（结构化，稳定序列化）。"""
        params: dict[str, Any] = {}
        if self.body:
            params["body"] = self.body
        if self.info_scope:
            params["info_scope"] = self.info_scope
        return params

    def stamp_created(self) -> "AgentMessage":
        """写入创建/更新时间（本地审计用；Java 侧另按表默认值落库）。"""
        now = utc_now_iso8601_ms()
        self.created_at = self.created_at or now
        self.updated_at = now
        return self

    def to_callback_payload(self) -> dict[str, Any]:
        """转换为 ``CallbackMessageRequest`` 载荷（写 ``agent_messages``）。

        按契约把 ``info_scope``（dict→JSON 字符串）与 ``priority``（int→字符串）
        转换；``None`` 字段不发送（``exclude_none`` 语义）。
        """
        payload: dict[str, Any] = {
            "request_id": self.request_id,
            "workspace_id": self.workspace_id,
            "sender_agent_id": self.sender_agent_id,
            "recipient_agent_id": self.recipient_agent_id,
            "message_type": self.message_type,
            "task_id": self.task_id,
            "dedup_key": self.dedup_key,
            "purpose": self.purpose,
            "info_scope": (
                json.dumps(self.info_scope, ensure_ascii=False)
                if self.info_scope is not None
                else None
            ),
            "body": self.body,
            "status": self.status,
            "priority": str(self.priority),
            "token_budget": self.token_budget,
        }
        return {key: value for key, value in payload.items() if value is not None}


def build_response(
    request: AgentMessage,
    *,
    body: Optional[dict[str, Any]] = None,
    status: MessageStatus = "answered",
    response_type: Optional[MessageType] = None,
) -> AgentMessage:
    """由请求构造对应响应消息（接收方↔发送方对调，``request_id`` 关联原请求）。"""
    return AgentMessage(
        workspace_id=request.workspace_id,
        sender_agent_id=request.recipient_agent_id or request.sender_agent_id,
        recipient_agent_id=request.sender_agent_id,
        message_type=response_type or _default_response_type(request.message_type),
        task_id=request.task_id,
        request_id=request.request_id or request.dedup_key,
        purpose=f"对 {request.message_type} 的响应",
        body=body or {},
        status=status,
        priority=request.priority,
        token_budget=request.token_budget,
    ).stamp_created()


def _default_response_type(request_type: str) -> MessageType:
    """请求类型 → 默认响应类型映射。"""
    mapping: dict[str, MessageType] = {
        "info_request": "info_response",
        "task_delegate": "task_accept",
    }
    return mapping.get(request_type, "info_response")


__all__ = [
    "DEFAULT_TOKEN_BUDGET",
    "MESSAGE_STATUSES",
    "MESSAGE_TYPES",
    "PROTOCOL_MESSAGE_TYPES",
    "REQUEST_MESSAGE_TYPES",
    "AgentMessage",
    "MessageStatus",
    "MessageType",
    "build_response",
    "compute_dedup_key",
]