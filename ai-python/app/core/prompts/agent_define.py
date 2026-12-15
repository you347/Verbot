"""自然语言创建 Agent 的 Prompt 模板与结构化定义 Schema（M1-B）。

依据
----
- ``doc/电子规划/p2/M1_最小闭环任务书.md`` M1-B 卡：自然语言 → 结构化 Agent 定义草稿
  （含输入/输出 JSON Schema），**仅草稿、不落库**；不得强制用户接受 LLM 结果；
  LLM 失败须有兜底草稿（不阻塞创建）。
- ``contracts/openapi/java-api.yaml#AgentDraftDefinition``（真源）：
  ``{name, duty, capabilities[], boundaries, tools[], memory_scope, comm_permissions,
  io_schema{input,output}, done_conditions, error_policy}``。
- ``doc/电子规划/p1/P1落地设计.md`` §5.3（结构化输出与解析失败兜底）、
  ``app/core/prompts/intent.py``（同族写法：模板只描述约束，schema 由代码侧约束）。

选型说明
--------
输出格式由 ``with_structured_output(..., method="function_calling", include_raw=True)``
的 pydantic schema 约束（与 ``app/core/intent.py`` 一致，实测与百炼 Tool Calls 兼容）；
本模板中的字段说明是给模型看的人类可读约束，两者需保持一致。

本模块职责（遵循 ``app/core/prompts/__init__.py`` 约定：只放模板常量与纯函数，不发请求）
----------------------------------------------------------------------------
1. 渲染「自然语言 → Agent 定义」的 system prompt；
2. 提供结构化输出的 pydantic Schema（``AgentDraftDefinition``）；
3. 提供**兜底草稿**（``build_fallback_draft``）与字段归一化（``normalize_draft``），
   LLM 失败 / 输出不合法时由路由层使用。

LLM 调用与「重试 → 兜底」编排在 ``app/routers/agent_draft.py``（路由层），
本模块**不**导入 ``app.core.llm``、不发任何请求。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

PROMPT_ID = "agent_define"
PROMPT_VERSION = "1"

#: Agent 名称长度上限（与 java-api.yaml#AgentCreateRequest.name 校验一致）
_NAME_MAX_LEN = 50

#: 职能描述长度上限（与 java-api.yaml#AgentCreateRequest.role_description 校验一致）
_DUTY_MAX_LEN = 500

#: 默认输入/输出 JSON Schema（模型缺失时兜底填充，保证草稿必含 Schema）
_DEFAULT_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": True,
}
_DEFAULT_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": True,
}

#: 记忆范围枚举（契约 AgentDraftDefinition.memory_scope 为 string，此处给推荐取值）
MEMORY_SCOPES: tuple[str, ...] = ("private", "shared", "none")


class AgentDraftIOSchema(BaseModel):
    """Agent 草稿的输入/输出 JSON Schema（契约 AgentDraftIOSchema）。"""

    model_config = ConfigDict(extra="ignore")

    input: Optional[dict[str, Any]] = Field(
        default=None, description="输入 JSON Schema（描述该 Agent 接受什么输入）"
    )
    output: Optional[dict[str, Any]] = Field(
        default=None, description="输出 JSON Schema（描述该 Agent 产出什么结构）"
    )


class AgentDraftDefinition(BaseModel):
    """结构化 Agent 定义草稿（契约 AgentDraftDefinition，字段逐一对应）。

    同时用作 ``with_structured_output`` 的输出 schema——字段名与契约一致，
    使模型直接产出可落库/可回填表单的结构。
    """

    model_config = ConfigDict(extra="ignore")

    name: str = Field(default="", description="Agent 名称建议（不超过 50 字）")
    duty: str = Field(default="", description="身份职能描述，对应 agent_configs.role_description")
    capabilities: list[str] = Field(default_factory=list, description="能力标签列表")
    boundaries: list[str] = Field(default_factory=list, description="职责边界 / 禁止事项")
    tools: list[str] = Field(default_factory=list, description="建议使用的工具 / Skill 编码")
    memory_scope: str = Field(default="private", description="记忆范围：private/shared/none")
    comm_permissions: dict[str, Any] = Field(
        default_factory=dict, description="通信权限（谁可向本 Agent 请求、本 Agent 可向谁请求）"
    )
    io_schema: AgentDraftIOSchema = Field(
        default_factory=AgentDraftIOSchema, description="输入/输出 JSON Schema"
    )
    done_conditions: list[str] = Field(default_factory=list, description="完成条件")
    error_policy: str = Field(default="", description="错误处理策略")


def build_agent_define_system_prompt(
    description: str,
    *,
    language: Optional[str] = None,
    retry_hint: bool = False,
) -> str:
    """渲染「自然语言 → Agent 结构化定义」的 system prompt。

    Args:
        description: 用户的自然语言描述（中/英文），描述期望的 Agent 职能与边界。
        language: 输出本地化语言（``zh`` / ``en``，可选）；缺省时随描述语言。
        retry_hint: 为真时追加「上次输出不合法」的重试提示（解析失败重试第 2 次使用）。

    Returns:
        完整的 system prompt 文本。
    """
    lang_hint = {
        "zh": "请用中文填写 name/duty 等文本字段。",
        "en": "Please write textual fields (name/duty, etc.) in English.",
    }.get((language or "").strip().lower(), "文本字段语言与用户描述保持一致。")

    sections: list[str] = []

    sections.append(
        "【任务】\n"
        "你是 Agent 配置设计助手。请把下面这段自然语言描述，转写成一个**结构化**的 Agent 定义，"
        "用于后续创建多 Agent 系统中的智能体。只依据描述合理推断，不要编造与描述无关的职责。"
    )

    sections.append(
        "【用户描述（唯一输入依据）】\n"
        f"{description.strip()}"
    )

    sections.append(
        "【输出字段说明（严格按此结构，不要输出任何解释性文字）】\n"
        "- name：Agent 名称建议，简短（不超过 50 字）\n"
        "- duty：身份职能描述，一句话说明它是谁、负责什么\n"
        "- capabilities：能力标签数组（如 [\"data_analysis\", \"report_writing\"]）\n"
        "- boundaries：职责边界 / 禁止事项数组\n"
        "- tools：建议使用的工具 / Skill 编码数组（可为空数组）\n"
        "- memory_scope：记忆范围，取 \"private\" / \"shared\" / \"none\" 之一\n"
        "- comm_permissions：通信权限对象（如 {\"can_request\": [...], \"can_be_requested_by\": [...]}）\n"
        "- io_schema：对象，必须同时含 input 与 output 两个 **JSON Schema** 字段，"
        "分别描述该 Agent 接受什么输入、产出什么结构化结果\n"
        "- done_conditions：完成条件数组\n"
        "- error_policy：错误处理策略（字符串）"
    )

    sections.append(
        "【硬性约束】\n"
        "1) io_schema.input 与 io_schema.output 必须是合法的 JSON Schema（至少含 type 字段），"
        "**不得为空**；\n"
        "2) capabilities / boundaries / done_conditions 必须为字符串数组，无内容时给空数组；\n"
        "3) 不得输出 Markdown、注释或多余文字，只输出结构化对象。"
    )

    sections.append(f"【语言】{lang_hint}")

    if retry_hint:
        sections.append(
            "【重试提示】上一次输出不是合法结果（字段缺失 / 非法 JSON / io_schema 缺失）。"
            "请严格按上述字段名与结构重新输出。"
        )

    return "\n\n".join(sections)


def _derive_name(description: str) -> str:
    """从描述派生一个合法（非空、≤50 字）的 Agent 名称。"""
    first_line = (description or "").strip().splitlines()[0] if description.strip() else ""
    candidate = first_line.strip().strip("。！？.!?，,;；")
    if not candidate:
        candidate = "新 Agent"
    return candidate[:_NAME_MAX_LEN]


def _clip_duty(description: str) -> str:
    text = (description or "").strip()
    return text[:_DUTY_MAX_LEN] if text else "由用户描述创建的 Agent"


def build_fallback_draft(
    description: str,
    language: Optional[str] = None,
) -> AgentDraftDefinition:
    """构造兜底草稿（LLM 失败或输出不可解析时使用，不阻塞创建）。

    兜底草稿仍**包含**输入/输出 JSON Schema（满足 M1-B 陷阱②：输出必须含 Schema），
    并保留用户原始描述作为 duty，供前端预览编辑。
    """
    logger.warning("自然语言创建 Agent：使用兜底草稿（LLM 不可用或输出不合法）")
    return AgentDraftDefinition(
        name=_derive_name(description),
        duty=_clip_duty(description),
        capabilities=[],
        boundaries=[],
        tools=[],
        memory_scope="private",
        comm_permissions={},
        io_schema=AgentDraftIOSchema(
            input=dict(_DEFAULT_INPUT_SCHEMA),
            output=dict(_DEFAULT_OUTPUT_SCHEMA),
        ),
        done_conditions=[],
        error_policy="执行失败时记录错误并返回可读信息，不静默中断。",
    )


def normalize_draft(parsed: AgentDraftDefinition, description: str) -> AgentDraftDefinition:
    """补齐模型输出中的空缺字段，确保草稿可用（尤其 io_schema 必含输入/输出）。"""
    name = (parsed.name or "").strip() or _derive_name(description)
    duty = (parsed.duty or "").strip() or _clip_duty(description)

    io_schema = parsed.io_schema or AgentDraftIOSchema()
    input_schema = io_schema.input if isinstance(io_schema.input, dict) and io_schema.input else dict(
        _DEFAULT_INPUT_SCHEMA
    )
    output_schema = io_schema.output if isinstance(io_schema.output, dict) and io_schema.output else dict(
        _DEFAULT_OUTPUT_SCHEMA
    )

    memory_scope = (parsed.memory_scope or "").strip()
    if memory_scope not in MEMORY_SCOPES:
        memory_scope = "private"

    return AgentDraftDefinition(
        name=name[:_NAME_MAX_LEN],
        duty=duty[:_DUTY_MAX_LEN],
        capabilities=[str(item) for item in (parsed.capabilities or [])],
        boundaries=[str(item) for item in (parsed.boundaries or [])],
        tools=[str(item) for item in (parsed.tools or [])],
        memory_scope=memory_scope,
        comm_permissions=parsed.comm_permissions if isinstance(parsed.comm_permissions, dict) else {},
        io_schema=AgentDraftIOSchema(input=input_schema, output=output_schema),
        done_conditions=[str(item) for item in (parsed.done_conditions or [])],
        error_policy=(parsed.error_policy or "").strip(),
    )


__all__ = [
    "AgentDraftDefinition",
    "AgentDraftIOSchema",
    "MEMORY_SCOPES",
    "PROMPT_ID",
    "PROMPT_VERSION",
    "build_agent_define_system_prompt",
    "build_fallback_draft",
    "normalize_draft",
]