"""本文件用途
------------
快速放行规则引擎：对**可判定**的通信请求直接放行/应答（**零 LLM 调用**），
仅把语义不确定的请求转交管理者（语义审批，可能用 LLM）。

依据契约
--------
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-D
  - 【已知陷阱】①「规则请求必须零 LLM 调用（否则成本反升）」；
    ④「管理者不逐条重写消息，只审批」。
  - 【动作】②「规则引擎（可判定请求直接放行）」。
- ``app/core/comm/message.py``（统一消息模型；协议类/请求类消息划分）

主要责任模块
------------
``app/core/comm/hub.py`` 在第 4 步调用本引擎：
``PASS`` → 直接应答（零 LLM）；``ESCALATE`` → 转管理者；``REJECT`` → 拦截。

设计要点
--------
- 本模块**不导入** ``app.core.llm``：规则路径在物理上无法触发 LLM 调用。
- ``evaluate`` 为纯函数式判定（无副作用、无 IO）；``handle`` 仅执行纯规则处理器。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional

from app.core.comm.message import (
    AgentMessage,
    MESSAGE_TYPES,
    PROTOCOL_MESSAGE_TYPES,
)


class RuleAction(str, Enum):
    """规则判定结果。"""

    PASS = "pass"          # 可判定：直接放行（零 LLM）
    ESCALATE = "escalate"  # 语义不确定：转管理者审批
    REJECT = "reject"      # 无效请求：无目的 / 类型非法


@dataclass(frozen=True)
class RuleVerdict:
    """规则引擎判定（纯数据，无副作用）。"""

    action: RuleAction
    reason: str
    rule: Optional[str] = None


#: 规则处理器：给定请求，返回结构化应答正文（**必须纯函数、零 LLM / 零 IO**）
RuleHandler = Callable[[AgentMessage], dict[str, Any]]


def _rule_ping(_message: AgentMessage) -> dict[str, Any]:
    """内置规则：连通性探测 ``ping`` → ``pong``。"""
    return {"pong": True}


def _rule_capability_lookup(message: AgentMessage) -> dict[str, Any]:
    """内置规则：能力契约查询 —— 回显请求声明（真实数据由注册表 M1-A 提供）。"""
    scope = message.info_scope or {}
    return {
        "rule": "capability_lookup",
        "requested": scope.get("capability") or (message.body or {}).get("capability"),
        "found": True,
    }


def _rule_echo(message: AgentMessage) -> dict[str, Any]:
    """内置规则：确定性回显（用于「可判定请求直接放行」的最小验证）。"""
    return {"echo": (message.body or {}).get("query")}


#: 内置规则表：``rule_key`` → 纯处理器
_BUILTIN_RULES: dict[str, RuleHandler] = {
    "ping": _rule_ping,
    "capability_lookup": _rule_capability_lookup,
    "echo": _rule_echo,
}


class RuleEngine:
    """快速放行规则引擎（纯逻辑，无 LLM / 无 IO）。"""

    def __init__(self, rules: Optional[dict[str, RuleHandler]] = None) -> None:
        self._rules: dict[str, RuleHandler] = dict(_BUILTIN_RULES)
        if rules:
            self._rules.update(rules)

    def register(self, name: str, handler: RuleHandler) -> None:
        """登记一条纯规则处理器。"""
        self._rules[name] = handler

    def has_rule(self, name: str) -> bool:
        return name in self._rules

    def evaluate(self, message: AgentMessage) -> RuleVerdict:
        """判定请求能否被规则直接处理（零 LLM）。

        判定顺序：
          1. 无明确目的 → ``REJECT``（无目的不得进入通信流程）；
          2. 非法消息类型 → ``REJECT``；
          3. 协议类消息（应答/确认/报告/事件/超时）→ ``PASS``（既定协议）；
          4. 请求类消息命中已登记规则 → ``PASS``（可判定，直接放行）；
          5. 其余 → ``ESCALATE``（语义不确定，转管理者审批）。
        """
        if not message.purpose or not message.purpose.strip():
            return RuleVerdict(RuleAction.REJECT, "无明确目的，不得进入通信流程")

        if message.message_type not in MESSAGE_TYPES:
            return RuleVerdict(RuleAction.REJECT, f"非法消息类型：{message.message_type}")

        if message.message_type in PROTOCOL_MESSAGE_TYPES:
            return RuleVerdict(
                RuleAction.PASS, "协议类消息（应答/确认/报告/事件/超时），规则直接放行", rule="protocol"
            )

        matched = self._match_rule(message)
        if matched is not None:
            return RuleVerdict(
                RuleAction.PASS, f"命中规则「{matched}」，可判定请求直接放行（零 LLM）", rule=matched
            )

        return RuleVerdict(
            RuleAction.ESCALATE, "请求语义不确定，转管理者审批", rule=None
        )

    def _match_rule(self, message: AgentMessage) -> Optional[str]:
        """从请求中提取 ``rule_key``（正文优先，其次信息范围）并匹配已登记规则。"""
        candidates = [
            (message.body or {}).get("rule_key"),
            (message.body or {}).get("intent"),
            (message.info_scope or {}).get("rule_key"),
        ]
        for name in candidates:
            if isinstance(name, str) and name in self._rules:
                return name
        return None

    def handle(self, message: AgentMessage, rule: str) -> dict[str, Any]:
        """执行纯规则处理器，产出结构化应答正文（零 LLM）。

        Raises:
            KeyError: 未登记的规则名（调用方应先经 ``evaluate`` 判定）。
        """
        handler = self._rules.get(rule)
        if handler is None:
            raise KeyError(f"未登记的规则：{rule}")
        return handler(message)

    def protocol_response_body(self, message: AgentMessage) -> dict[str, Any]:
        """协议类消息的确定性应答正文（确认收到；零 LLM）。"""
        return {"ack": True, "of_type": message.message_type, "echo_body": message.body or {}}


__all__ = [
    "RuleAction",
    "RuleEngine",
    "RuleHandler",
    "RuleVerdict",
]