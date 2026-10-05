"""本文件用途
------------
意图识别：把用户自然语言输入归类为执行意图，并决定命令模式（plan / goal）与拟用技能。

依据契约
--------
- ``scaffold_spec.md``
  - §1 边界铁律 3：Java 不做 AI 判断，Python 不做身份认证（意图判断属 AI 侧职责，归 Python）
  - §8 模型与语音：LLM 默认 ``qwen3.8-flash``，复杂推理用 ``qwen3.8-max``
- ``contracts/openapi/python-internal.yaml``：
  ``command_mode`` 枚举为 ``plan`` / ``goal``（TaskExecuteRequest）
- ``contracts/ws/events.md`` §5.5：``plan`` 模式下需生成计划并发 ``plan_review`` 事件待用户确认

主要责任模块
------------
core 层；由 ``app/core/orchestrator.py`` 在任务启动阶段调用。

模式说明
--------
- ``plan``：先规划再执行 —— 生成步骤列表，经 ``plan_review`` 事件请用户确认后再跑。
- ``goal``：直接执行 —— 以目标为导向，边思考边推进（仍会发 ``task_progress``）。

实现说明（P1 第二刀，2026-10-06）
--------------------------------
1. 用 ``app.core.llm.build_chat_model("chat", temperature=0.2)`` 做结构化输出；
   schema 用 pydantic 模型经 LangChain ``with_structured_output`` 约束。
2. ``explicit_command_mode`` 给出时跳过模式判定，但仍调 LLM 提取 intent 标签与拟用技能。
3. 拟用技能必须落在 ``agent_config.skills`` 与 ``app/tools/registry.py`` 的 ``list_enabled()``
   交集内；再过 ``app/safety/sandbox_guard.py`` 兜底门禁（双保险）。
4. LLM 调用失败 / 输出无法解析 → 降级为透传 ``explicit_command_mode`` 或默认 ``goal``，
   ``intent="unknown"``、``confidence=0.0``，不抛 ``NotImplementedYetError``。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal, Optional

from app.schemas.internal import AgentConfig, CommandMode

logger = logging.getLogger(__name__)

#: 命令模式枚举（与契约一致）
COMMAND_MODES: tuple[CommandMode, ...] = ("plan", "goal")

#: 模式语义说明（供实现与文档复用）
COMMAND_MODE_DESCRIPTION: dict[str, str] = {
    "plan": "先生成执行计划，经用户确认（plan_review）后再执行",
    "goal": "以目标为导向直接执行，边思考边推进",
}

#: plan 模式判定关键词（用户输入命中即倾向 plan；LLM 仍可综合判定）
_PLAN_TRIGGER_KEYWORDS: tuple[str, ...] = (
    "计划", "分步", "先规划", "先做计划", "步骤",
)

#: plan 模式判定流程指示词（"先...再...然后..."等强信号）
_PLAN_FLOW_MARKERS: tuple[str, ...] = ("先", "再", "然后", "接着", "最后", "之后")

#: 高风险动作关键词（删除/移动/执行代码/写文件 → 默认 plan）
_HIGH_RISK_KEYWORDS: tuple[str, ...] = (
    "删除", "移除", "移动", "重命名", "执行代码", "运行脚本", "写文件", "覆盖", "清空",
)


@dataclass
class IntentResult:
    """意图识别结果。"""

    command_mode: CommandMode
    intent: str
    confidence: float = 0.0
    suggested_skills: list[str] = field(default_factory=list)
    requires_plan_review: bool = False


class _IntentClassification(BaseModel):  # type: ignore[name-defined]
    """LLM 结构化输出 schema（pydantic 模型，仅供 with_structured_output 使用）。

    注意：本类在函数内部按需构造，避免未安装 langchain_openai 时顶层导入失败。
    此处声明为模块级仅作可读性参考，真实使用见 ``classify`` 内部实现。
    """

    command_mode: Literal["plan", "goal"]
    intent: str
    confidence: float
    suggested_skills: list[str]
    requires_plan_review: bool


def _collect_candidate_skills(agent_config: Optional[AgentConfig]) -> list[str]:
    """取 ``agent_config.skills`` 与工具注册表 ``list_enabled()`` 的交集。

    返回按 code 排序的列表，供 LLM 在该集合内选技能，避免输出越界技能。
    """
    if agent_config is None or not agent_config.skills:
        return []
    # 函数内部导入，避免未安装依赖时本模块导入即失败
    from app.tools.registry import get_tool_registry  # noqa: WPS433

    registry = get_tool_registry()
    enabled_codes = {spec.code for spec in registry.list_enabled()}
    skill_codes = {s.skill_code for s in agent_config.skills}
    return sorted(skill_codes & enabled_codes)


def _filter_skills(suggested: list[str], candidates: list[str]) -> list[str]:
    """过滤 LLM 输出的技能：只保留候选集合内的，并经门禁兜底校验。

    候选集合已经在 ``_collect_candidate_skills`` 中过 ``list_enabled()``
    （该步已过滤 P0/P1 禁用工具），这里再调 ``guard_tools`` 作为安全网，
    防止 LLM 输出任意字符串或候选集合外的高危工具。
    """
    candidate_set = set(candidates)
    filtered = [code for code in suggested if code in candidate_set]

    # 兜底门禁：若 LLM 输出的技能里残留 shell_exec/code_exec（不应发生，
    # 因为 candidates 已过 list_enabled），命中即整体清空，避免越权
    from app.safety.sandbox_guard import guard_tools  # noqa: WPS433

    try:
        guard_tools(filtered)
    except Exception as exc:  # noqa: BLE001
        logger.warning("意图识别：拟用技能命中门禁，已清空：%s", exc)
        return []
    return filtered


def _build_system_prompt(candidate_skills: list[str]) -> str:
    """构造 LLM 系统提示词。"""
    skills_text = ", ".join(candidate_skills) if candidate_skills else "(无可用技能)"
    return (
        "你是 Verbot 的意图识别模块。请把用户输入分类为执行意图，并决定命令模式。\n\n"
        "命令模式规则：\n"
        "- plan：多步任务（含「先...再...然后...」流程指示）、高风险动作（删除/移动/"
        "执行代码/写文件/覆盖/清空）、用户显式说「计划」「分步」「先规划」等关键词。\n"
        "- goal：单步问答、查询、读取、闲聊；以目标为导向直接执行。\n\n"
        f"可选技能集合（必须在此范围内选择，不能编造新技能）：[{skills_text}]\n"
        "字段说明：\n"
        "- command_mode：plan / goal\n"
        "- intent：意图标签（中文短语，如「文件搜索」「代码问答」「闲聊」）\n"
        "- confidence：0.0 ~ 1.0\n"
        "- suggested_skills：从可选技能集合内挑选真正需要的子集；不需要技能时返回 []\n"
        "- requires_plan_review：command_mode == \"plan\" 时为 true\n\n"
        "严格按 schema 输出，不要包含任何解释性文字。"
    )


def _fallback_result(
    explicit_command_mode: Optional[CommandMode],
    *,
    reason: str,
) -> IntentResult:
    """LLM 调用失败时的降级结果。"""
    logger.warning("意图识别降级：%s", reason)
    mode: CommandMode = explicit_command_mode or "goal"
    return IntentResult(
        command_mode=mode,
        intent="unknown",
        confidence=0.0,
        suggested_skills=[],
        requires_plan_review=(mode == "plan"),
    )


async def classify(
    input_text: str,
    *,
    agent_config: Optional[AgentConfig] = None,
    explicit_command_mode: Optional[CommandMode] = None,
) -> IntentResult:
    """识别用户意图并确定命令模式。

    Args:
        input_text: 用户输入文本（可能来自 ASR 转写）。
        agent_config: Agent 配置；其 ``skills`` 用于约束可调用的技能集合。
        explicit_command_mode: Java 显式指定的模式；给出时不再做自然语言判断
            （但仍调 LLM 提取 intent 标签与拟用技能）。

    Returns:
        IntentResult: 命令模式、意图标签、置信度与拟用技能。

    降级策略：
        LLM 调用失败 / 输出无法解析 → 透传 ``explicit_command_mode`` 或默认 ``goal``，
        ``intent="unknown"``、``confidence=0.0``、``suggested_skills=[]``。
        不抛 ``NotImplementedYetError``（orchestrator 的 classify_intent 节点保留
        ``NotImplementedYetError`` 兜底作为安全网，本函数实现后理论上不再触发）。
    """
    if not input_text or not input_text.strip():
        return _fallback_result(explicit_command_mode, reason="空输入")

    candidate_skills = _collect_candidate_skills(agent_config)
    system_prompt = _build_system_prompt(candidate_skills)

    # 函数内部导入，避免未安装 langchain_openai / pydantic 时本模块导入即失败
    try:
        from app.core.llm import build_chat_model  # noqa: WPS433
        from langchain_core.messages import HumanMessage, SystemMessage  # noqa: WPS433
        from pydantic import BaseModel, Field  # noqa: WPS433
    except ImportError as exc:
        return _fallback_result(
            explicit_command_mode,
            reason=f"依赖缺失：{exc}",
        )

    # 在函数内部定义 schema 类，确保只在依赖可用时才被构造
    class _Schema(BaseModel):
        """LLM 结构化输出 schema（运行时构造，避免顶层导入失败）。"""

        model_config = {"protected_namespaces": ()}

        command_mode: Literal["plan", "goal"] = Field(
            description="命令模式：plan 需先生成计划待用户确认，goal 直接执行"
        )
        intent: str = Field(description="意图标签，中文短语")
        confidence: float = Field(description="置信度 0.0~1.0", ge=0.0, le=1.0)
        suggested_skills: list[str] = Field(
            default_factory=list,
            description="从可选技能集合内挑选的真正需要的子集",
        )
        requires_plan_review: bool = Field(
            description="command_mode == 'plan' 时为 true"
        )

    try:
        llm = build_chat_model("chat", temperature=0.2)
        structured_llm = llm.with_structured_output(_Schema)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=input_text),
        ]
        result = await structured_llm.ainvoke(messages)
    except Exception as exc:  # noqa: BLE001
        return _fallback_result(
            explicit_command_mode,
            reason=f"LLM 调用失败：{exc}",
        )

    # 显式模式优先：覆盖 LLM 的 command_mode 判定
    if explicit_command_mode is not None:
        command_mode: CommandMode = explicit_command_mode
        logger.debug(
            "意图识别：使用 Java 显式指定的命令模式 %s（LLM 输出 %s 被覆盖）",
            explicit_command_mode,
            result.command_mode,
        )
    else:
        command_mode = result.command_mode

    suggested_skills = _filter_skills(list(result.suggested_skills), candidate_skills)

    return IntentResult(
        command_mode=command_mode,
        intent=result.intent,
        confidence=float(result.confidence),
        suggested_skills=suggested_skills,
        requires_plan_review=(command_mode == "plan"),
    )


__all__ = [
    "COMMAND_MODES",
    "COMMAND_MODE_DESCRIPTION",
    "IntentResult",
    "classify",
]
