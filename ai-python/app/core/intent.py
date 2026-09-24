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
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

from app.schemas.common import NotImplementedYetError
from app.schemas.internal import AgentConfig, CommandMode

logger = logging.getLogger(__name__)

#: 命令模式枚举（与契约一致）
COMMAND_MODES: tuple[CommandMode, ...] = ("plan", "goal")

#: 模式语义说明（供实现与文档复用）
COMMAND_MODE_DESCRIPTION: dict[str, str] = {
    "plan": "先生成执行计划，经用户确认（plan_review）后再执行",
    "goal": "以目标为导向直接执行，边思考边推进",
}


@dataclass
class IntentResult:
    """意图识别结果。"""

    command_mode: CommandMode
    intent: str
    confidence: float = 0.0
    suggested_skills: list[str] = field(default_factory=list)
    requires_plan_review: bool = False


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
        explicit_command_mode: Java 显式指定的模式；给出时不再做自然语言判断。

    Returns:
        IntentResult: 命令模式、意图标签、置信度与拟用技能。

    Raises:
        NotImplementedYetError: P1 之前恒抛出（骨架阶段）。

    TODO(P1)：实现要点
      1. 意图分类优先用小模型（``app.core.llm.build_chat_model("chat")``）做结构化输出；
         复杂多步输入再升级到 ``reasoning`` 档。注意 ``app.core.llm`` 依赖 langchain-openai，
         请在**函数内部**导入，避免本骨架在未安装该依赖时导入即失败；
      2. ``plan`` 模式的判定规则需与前端「计划确认弹窗」联动（contracts/ws/events.md §5.5）；
      3. 拟用技能必须落在 ``agent_config.skills`` 与 ``app/tools/registry.py`` 的交集内，
         且经 ``app/safety/sandbox_guard.py`` 过滤掉 P0/P1 禁用工具。
    """
    if explicit_command_mode is not None:
        # 显式模式无需 AI 判断，此处仅记录，真正的技能选择仍在 P1 实现
        logger.debug("意图识别：使用 Java 显式指定的命令模式 %s", explicit_command_mode)
    raise NotImplementedYetError("TODO(P1)：意图识别尚未实现")


__all__ = [
    "COMMAND_MODES",
    "COMMAND_MODE_DESCRIPTION",
    "IntentResult",
    "classify",
]