"""长期记忆抽取提示词（``memory.extract_and_store_memories`` 专用）。

模板只描述抽取约束；敏感信息排除规则由 ``memory.py`` 的
``_MEMORY_SECRET_PATTERNS`` 在写入前二次兜底。
"""

from __future__ import annotations

PROMPT_ID = "memory_extract"
PROMPT_VERSION = "1"

EXTRACT_PROMPT_HEADER = (
    "你是记忆抽取器。请从下面的对话中**一次**抽取两类值得长期记住的条目，"
    "只输出一个 JSON 对象，不要解释、不要代码块，形如："
    '{"private": [{"category": "task_preference|experience|user_interaction_pattern", '
    '"content": "…", "confidence": "low|medium|high"}], '
    '"shared": [{"category": "preference|personal_info|habit|special_memory", '
    '"content": "…", "confidence": "low|medium|high"}]}。'
    "private = 只与当前 Agent 的协作方式有关（任务偏好 / 经验 / 交互模式）；"
    "shared = 跨 Agent 都成立的用户长期画像（偏好 / 个人信息 / 习惯 / 特殊记忆）。"
    "**禁止抽取任何密钥、密码、token、Authorization/鉴权凭据、身份证号、银行卡号**；"
    "对话中出现上述敏感信息时必须忽略、不得写入任何记忆条目。"
    "两类都允许为空数组；若完全无可抽取内容，输出 "
    '{"private": [], "shared": []}。\n\n对话：\n'
)


def build_memory_extract_prompt(dialogue: str) -> str:
    """拼接抽取提示词（不用 ``str.format``，避免 JSON 花括号被当占位符）。"""
    return EXTRACT_PROMPT_HEADER + dialogue


__all__ = [
    "EXTRACT_PROMPT_HEADER",
    "PROMPT_ID",
    "PROMPT_VERSION",
    "build_memory_extract_prompt",
]
