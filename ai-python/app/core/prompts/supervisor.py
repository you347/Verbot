"""多 Agent 管理者（ManagerAgent）语义审批 / 冲突裁决 / 汇总提示词。

只放模板常量与纯渲染器；LLM 调用与降级逻辑仍在 orchestrator（ManagerAgent）。
"""

from __future__ import annotations

from typing import Any, Mapping

PROMPT_ID = "manager"
PROMPT_VERSION = "1"

APPROVAL_SYSTEM_PROMPT = (
    "你是多 Agent 系统的管理者，只做**通信请求的语义审批**。"
    "判断请求是否有明确目的、是否越权或冗余。"
    '只返回 JSON：{"approved": true|false, "reason": "简述"}。'
)

ARBITRATE_SYSTEM_PROMPT = (
    "你是多 Agent 系统的管理者，只做**结论冲突裁决**。"
    "请找出各报告之间相互矛盾或需要人工关注的结论。"
    '只返回 JSON：{"conflicts": [{"topic": "...", "detail": "...", '
    '"sources": [任务ID...]}]}。'
)

AGGREGATE_SYSTEM_PROMPT = (
    "你是多 Agent 系统的管理者，只做**报告汇总**（不重写各条消息）。"
    "基于已有结构化报告，产出父任务的汇总结论；**每条结论必须标注来源任务 ID**，"
    "不得因多份报告雷同即认定结论正确。"
    '只返回 JSON：{"summary": "...", "conclusions": '
    '[{"claim": "...", "sources": [任务ID...]}], "open_issues": ["..."]}。'
)


def render_approval_user_prompt(message: Any) -> str:
    """通信请求语义审批的用户提示词。"""

    def _f(key: str) -> Any:
        if isinstance(message, Mapping):
            return message.get(key)
        return getattr(message, key, None)

    return (
        f"发送方={_f('sender_agent_id')} 接收方={_f('recipient_agent_id')} "
        f"类型={_f('message_type')} 目的={_f('purpose')} "
        f"信息范围={_f('info_scope')} 正文={_f('body')}"
    )


__all__ = [
    "AGGREGATE_SYSTEM_PROMPT",
    "APPROVAL_SYSTEM_PROMPT",
    "ARBITRATE_SYSTEM_PROMPT",
    "PROMPT_ID",
    "PROMPT_VERSION",
    "render_approval_user_prompt",
]
