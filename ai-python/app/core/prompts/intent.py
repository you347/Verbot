"""意图识别 Prompt 模板（app/core/intent.py 专用）。

依据
----
- ``doc/电子规划/p1/P1落地设计.md`` §5.3：``intent`` 节点用 JSON Output，并实现解析失败兜底
- ``doc/电子规划/p1/P1-Wave1任务提示词.md`` T3 卡「动作」第 4 条：
  Prompt 需含任务说明 / 运行时注入的候选技能集 / ASR 转写鲁棒性提示 /
  严格输出格式 / 命令模式判定规则

选型说明
--------
输出格式在代码侧由 ``with_structured_output(..., method="function_calling")``
的 pydantic schema 约束（已实测与百炼 Tool Calls 兼容）；本模板中的 JSON 字段说明
是给模型看的人类可读约束，两者需保持一致。

敏感信息
--------
本模板只接受 Agent 的 ``system_prompt`` 作为可选背景，**不得**接收 api_key_id /
api_key_alias / workspace_path 等敏感配置（见 T3 卡「已知陷阱」第 13 条）。
"""

from __future__ import annotations

PROMPT_ID = "intent"
PROMPT_VERSION = "1"

#: 意图标签 → 中文语义（与 app/core/intent.py 的 INTENT_LABELS 一一对应；
#: 由 tests/test_intent.py 断言两者同步）
INTENT_LABEL_DESCRIPTIONS: dict[str, str] = {
    "file_query": "查询或列出工作区中的文件（只看清单、不读内容），通常用 file_search",
    "file_read": "读取某个文件的具体内容，通常用 file_read",
    "file_write": "新建、写入或保存文件（属高风险写操作），通常用 file_write",
    "web_query": "联网检索资料或抓取指定网页，通常用 web_search / web_scrape",
    "system_query": "查询系统或运行环境状态（CPU、内存、磁盘、进程等），通常用 system_monitor",
    "chitchat": "闲聊、打招呼，或无需任何工具即可直接回答的纯问答",
    "complex_task": "需要拆成多个步骤才能完成的任务（出现「先…再…然后…最后」等流程），倾向 plan 模式",
}

#: 命令模式判定规则（写进 Prompt，让模型据此给 command_mode）
COMMAND_MODE_RULES = """命令模式判定规则：
- 选择 plan：任务包含多个先后依赖的步骤；或用户显式要求「做计划 / 分步 / 先规划」；
  或涉及高风险写操作（写文件、删除、移动、重命名、覆盖、清空）。
- 选择 goal：单步的查询、读取、检查或闲聊问答，可一次性直接完成。"""


def build_intent_system_prompt(
    *,
    candidate_skills: list[str],
    agent_system_prompt: str = "",
    retry_hint: bool = False,
) -> str:
    """渲染意图识别的 system prompt。

    Args:
        candidate_skills: 运行时候选集（``registry.list_enabled()`` 与
            ``agent_config.skills`` 的交集）；模型只能从中挑选技能。
        agent_system_prompt: Agent 的 ``system_prompt``（可选，仅用于理解语境）。
        retry_hint: 为真时追加「上次输出不合法」的重试提示（解析失败重试第 2 次使用）。

    Returns:
        完整的 system prompt 文本。
    """
    labels_guide = "\n".join(
        f"- {code}：{desc}" for code, desc in INTENT_LABEL_DESCRIPTIONS.items()
    )
    skills_text = ", ".join(candidate_skills) if candidate_skills else "（当前无可用技能）"

    sections: list[str] = []

    if agent_system_prompt and agent_system_prompt.strip():
        sections.append(
            "【Agent 背景（仅供理解语境，不要据此改变标签集）】\n"
            f"{agent_system_prompt.strip()}"
        )

    sections.append(
        "【任务】\n"
        "把用户输入归类为下面固定标签集中的一个意图，判定命令模式，"
        "并从给定候选技能中选出真正需要的子集。"
    )

    sections.append("【意图标签集（只能从中选一个，不得自造标签）】\n" + labels_guide)

    sections.append(
        "【候选技能集（只能从中选，不得编造不存在的技能；不需要技能则返回空数组）】\n"
        f"[{skills_text}]"
    )

    sections.append(COMMAND_MODE_RULES)

    sections.append(
        "【输入说明】\n"
        "用户输入可能来自语音转写，存在口语化、无标点、同音字或重复词，"
        "请按最可能的真实意图理解，不要因表述不规范而放弃分类。"
    )

    sections.append(
        "【输出要求】\n"
        "严格输出一个 JSON 对象，字段如下（不要输出任何解释性文字）：\n"
        "- command_mode：\"plan\" 或 \"goal\"\n"
        "- intent：上面的意图标签之一\n"
        "- confidence：0.0 ~ 1.0 的置信度（模型自评）\n"
        "- suggested_skills：候选技能集中真正需要的子集（字符串数组）\n"
        "- reasoning：一句话说明判断依据（可选）"
    )

    if retry_hint:
        sections.append(
            "【重试提示】上一次输出不是合法结果（字段缺失 / 枚举取值非法 / 非法 JSON）。"
            "请严格按上述字段名与取值范围重新输出。"
        )

    return "\n\n".join(sections)


__all__ = [
    "COMMAND_MODE_RULES",
    "INTENT_LABEL_DESCRIPTIONS",
    "PROMPT_ID",
    "PROMPT_VERSION",
    "build_intent_system_prompt",
]