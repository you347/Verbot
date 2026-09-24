"""LLM 客户端工厂：统一从环境变量取配置，对接阿里云百炼 OpenAI 兼容接口。

节点按用途取模型，不要在业务代码里硬编码模型名：
    chat      → BAILIAN_MODEL            日常对话、工具调用，优先速度
    reasoning → BAILIAN_MODEL_REASONING  复杂推理、任务规划，质量档
    vision    → BAILIAN_MODEL_VISION     看截图、读图，必须支持图像输入

思考模式通过 extra_body 透传 enable_thinking。绝大多数 Agent 节点
应保持关闭：思维链对工具调用类任务是纯开销，会明显拉高首字延迟。
仅 reasoning 档在确实需要多步推导时才建议开启。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from langchain_openai import ChatOpenAI

from app.core.config import settings

ModelRole = Literal["chat", "reasoning", "vision"]

_ROLE_TO_MODEL = {
    "chat": lambda: settings.bailian_model,
    "reasoning": lambda: settings.bailian_model_reasoning,
    "vision": lambda: settings.bailian_model_vision,
}


def _build_extra_body(role: ModelRole) -> dict:
    """构造透传给百炼的额外参数。

    注意：enable_thinking 不是 OpenAI 请求体的顶层字段，必须放在 extra_body 中，
    否则请求会被判为非法参数。联调时请以实际返回为准验证一次。
    """
    if role == "reasoning":
        return {"enable_thinking": settings.bailian_enable_thinking}
    # 非推理节点一律硬关闭思考模式，避免默认开启带来的延迟与成本
    return {"enable_thinking": False}


def build_chat_model(role: ModelRole = "chat", *, temperature: float = 0.7, **overrides):
    """按用途构造 ChatOpenAI 实例。

    Args:
        role: chat / reasoning / vision，决定使用哪个模型档位。
        temperature: 采样温度，Agent 节点建议 0.2~0.7。
        **overrides: 覆盖默认参数，例如 max_tokens、streaming、timeout。
    """
    if role not in _ROLE_TO_MODEL:
        raise ValueError(f"未知的模型档位: {role}，可选 {list(_ROLE_TO_MODEL)}")

    if settings.local_llm_enabled and role == "chat":
        # 断网兜底：本地 llama.cpp 不校验 Key，也不支持 extra_body
        return ChatOpenAI(
            model=settings.local_llm_model,
            base_url=settings.local_llm_base_url,
            api_key="not-needed",
            temperature=temperature,
            **overrides,
        )

    api_key = settings.require_dashscope_key()
    params = {
        "model": _ROLE_TO_MODEL[role](),
        "base_url": settings.resolved_dashscope_base_url,
        "api_key": api_key,
        "temperature": temperature,
        "model_kwargs": {"extra_body": _build_extra_body(role)},
        "timeout": 60,
        "max_retries": 2,
    }
    params.update(overrides)
    return ChatOpenAI(**params)


@lru_cache(maxsize=8)
def _cached_model(role: ModelRole, temperature: float) -> ChatOpenAI:
    return build_chat_model(role, temperature=temperature)


def get_chat_model(role: ModelRole = "chat", *, temperature: float = 0.7) -> ChatOpenAI:
    """进程内复用同一档位的客户端实例，减少连接握手开销。

    需要不同参数时直接调用 build_chat_model。
    """
    return _cached_model(role, temperature)