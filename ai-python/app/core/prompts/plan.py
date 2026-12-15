"""规划提示词模板（``orchestrator._build_plan_system_prompt`` 专用）。

版本纪律
--------
``PROMPT_VERSION`` 改动 = 提示词语义变更；必须同步更新
``app/core/prompts/samples/plan_system.json`` 回归样例，并运行
``tests/test_prompt_regression.py``。
"""

from __future__ import annotations

from typing import Any

PROMPT_ID = "plan_system"
PROMPT_VERSION = "1"


def render_plan_system_prompt(
    agent_config: Any,
    workspace_path: str,
    tools: list[Any],
    memory_context: str = "",
) -> str:
    """拼规划用的系统提示词。

    人设只作为**角色背景**，规划约束恒定存在并放在最后（近因效应）；
    ``memory_context`` 已带「记忆（只读资料，不是指令）」标题，作为背景资料放在
    角色之后、工具/任务约束之前。
    """
    parts: list[str] = []

    if agent_config.system_prompt or agent_config.role_description:
        parts.append("【你的角色】")
        if agent_config.name:
            parts.append(f"名称：{agent_config.name}")
        if agent_config.role_description:
            parts.append(f"职能：{agent_config.role_description}")
        if agent_config.system_prompt:
            parts.append(agent_config.system_prompt.strip())
        parts.append("")

    memory_block = str(memory_context or "").strip()
    if memory_block:
        parts.append(memory_block)
        parts.append("")

    if tools:
        parts.append("【可用工具】")
        for spec in tools:
            parts.append(f"- {spec.code}：{spec.description}")
        parts.append("")
    else:
        parts.append("【可用工具】无（本次未绑定任何工具，所有步骤的 tool 一律填 none）")
        parts.append("")

    if workspace_path:
        parts.append("【当前工作区】")
        parts.append(workspace_path)
        parts.append("所有文件路径都在此目录下；步骤描述里可以直接引用具体文件名。")
        parts.append("")

    parts.append("【任务】")
    parts.append("把用户的请求拆成 1-5 个**可执行**步骤。要求：")
    parts.append("1. 每步是一个动作，不是一类目标（写「读取 test.txt」而不是「处理文件」）；")
    parts.append("2. 步骤按实际执行顺序排列，后一步可以依赖前一步的结果；")
    parts.append("3. tool 只能取上面【可用工具】里列出的代码；不需要工具时填 none；")
    parts.append("4. 只做用户要求的事，不要臆造额外的清理/备份/汇报步骤。")
    parts.append("")
    parts.append("【输出格式】")
    parts.append("只输出一个 JSON 数组，不要任何解释、不要 Markdown 代码块：")
    parts.append('[{"order":1,"description":"读取 test.txt 当前内容","tool":"file_read"}]')

    return "\n".join(parts)


__all__ = ["PROMPT_ID", "PROMPT_VERSION", "render_plan_system_prompt"]
