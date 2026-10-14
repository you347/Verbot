"""本文件用途
------------
通信中心（Communication Hub）包入口：多 Agent 最小闭环的通信内核，
统一承载「统一消息模型 · 快速放行规则引擎 · 最小通信守卫 · 8 步通信流程」。

依据契约
--------
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-D（通信中心 + 快速放行规则引擎 + 最小通信守卫）
- ``database/schema.sql`` §8.3（``agent_messages`` 表 —— 统一消息结构真源）
- ``contracts/openapi/java-api.yaml`` ``CallbackMessageRequest`` / ``POST /api/v1/callback/messages``
- ``doc/架构决策记录.md`` §5（边界铁律：业务表只有 Java 能写，Python 经回调落库）

主要责任模块
------------
- ``message.py``     统一消息模型 + 去重键（SHA-256）
- ``rule_engine.py`` 快速放行规则引擎（可判定请求零 LLM 直放）
- ``guard.py``       最小通信守卫（去重缓存 + 预算硬兜底 + 分层循环检测）
- ``hub.py``         8 步通信流程编排（权限→共享记忆→去重→放行/审批→转发→Schema→日志→回写）
"""

from __future__ import annotations

from app.core.comm.guard import (
    CommGuard,
    DedupCache,
    GuardDecision,
    GuardLimits,
)
from app.core.comm.hub import (
    ApprovalResult,
    CommunicationHub,
    DispatchResult,
    WorkspaceRegistry,
    WorkspaceResolver,
    get_communication_hub,
    get_workspace_registry,
)
from app.core.comm.message import (
    MESSAGE_STATUSES,
    MESSAGE_TYPES,
    PROTOCOL_MESSAGE_TYPES,
    REQUEST_MESSAGE_TYPES,
    AgentMessage,
    MessageStatus,
    MessageType,
    compute_dedup_key,
)
from app.core.comm.rule_engine import RuleAction, RuleEngine, RuleVerdict

__all__ = [
    "MESSAGE_STATUSES",
    "MESSAGE_TYPES",
    "PROTOCOL_MESSAGE_TYPES",
    "REQUEST_MESSAGE_TYPES",
    "AgentMessage",
    "MessageStatus",
    "MessageType",
    "compute_dedup_key",
    "CommGuard",
    "DedupCache",
    "GuardDecision",
    "GuardLimits",
    "RuleAction",
    "RuleEngine",
    "RuleVerdict",
    "ApprovalResult",
    "CommunicationHub",
    "DispatchResult",
    "WorkspaceRegistry",
    "WorkspaceResolver",
    "get_communication_hub",
    "get_workspace_registry",
]