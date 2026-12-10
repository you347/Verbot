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
from typing import Any, Literal

from langchain_openai import ChatOpenAI as _BaseChatOpenAI

from app.core.config import settings

ModelRole = Literal["chat", "reasoning", "vision"]


class ChatOpenAI(_BaseChatOpenAI):
    """ChatOpenAI 的兼容子类：把供应商返回的原生 ``reasoning_content`` 带进消息。

    langchain-openai 只解析 OpenAI 标准字段，DashScope/DeepSeek 兼容模式返回的
    ``reasoning_content`` 会被丢弃。思考链需要展示模型真实思考内容，故在此补一层
    最小提取：仅写入 ``additional_kwargs['reasoning_content']``，不改变正文/工具调用，
    解析失败一律忽略（不影响正常对话）。
    """

    def _create_chat_result(self, response: Any, generation_info: Any = None) -> Any:
        result = super()._create_chat_result(response, generation_info)
        try:
            payload = response if isinstance(response, dict) else response.model_dump()
            choices = payload.get("choices") or []
            for generation, choice in zip(result.generations, choices):
                message = (choice or {}).get("message") or {}
                reasoning = message.get("reasoning_content") or message.get("reasoning")
                if isinstance(reasoning, str) and reasoning.strip():
                    generation.message.additional_kwargs["reasoning_content"] = (
                        reasoning.strip()
                    )
        except Exception:  # noqa: BLE001 - 解析失败不影响正常响应
            pass
        return result


#: 供单测直接验证解析层（运行时构造仍走模块级 ``ChatOpenAI``，便于测试替换）
_REASONING_CHAT_MODEL_CLASS = ChatOpenAI

_ROLE_TO_MODEL = {
    "chat": lambda: settings.bailian_model,
    "reasoning": lambda: settings.bailian_model_reasoning,
    "vision": lambda: settings.bailian_model_vision,
}


def _build_extra_body(role: ModelRole, enable_thinking: bool | None = None) -> dict:
    """构造透传给百炼的额外参数。

    注意：enable_thinking 不是 OpenAI 请求体的顶层字段，必须放在 extra_body 中，
    否则请求会被判为非法参数。联调时请以实际返回为准验证一次。

    ``enable_thinking`` 对 reasoning 与 chat 档生效（None 时 reasoning 沿用全局配置、
    chat 保持关闭）；vision 一律关闭。Agent 在模型设置里显式开启「透传思考模式」后，
    chat 档也能返回 ``reasoning_content``，供思考链展示。
    """
    if role in ("reasoning", "chat"):
        if enable_thinking is not None:
            return {"enable_thinking": bool(enable_thinking)}
        return {
            "enable_thinking": settings.bailian_enable_thinking
            if role == "reasoning"
            else False
        }
    return {"enable_thinking": False}


def build_chat_model(
    role: ModelRole = "chat",
    *,
    temperature: float = 0.7,
    model_name: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    enable_thinking: bool | None = None,
    **overrides,
):
    """按用途构造 ChatOpenAI 实例。

    Args:
        role: chat / reasoning / vision，决定使用哪个模型档位。
        temperature: 采样温度，Agent 节点建议 0.2~0.7。
        model_name: Agent 绑定的真实模型名；None 使用全局档位模型（旧口径）。
        base_url: 模型自定义 API 基础 URL；None 使用全局配置。
        api_key: 模型密钥明文；None 使用全局 DASHSCOPE_API_KEY。
        enable_thinking: reasoning/chat 档是否透传 thinking；None 时 reasoning
            沿用全局配置、chat 保持关闭。vision 档忽略（始终关闭）。
        **overrides: 覆盖默认参数，例如 max_tokens、streaming、timeout。

    Notes:
        Agent 级覆盖不得进入 ``get_chat_model`` 的进程缓存（``_cached_model``），
        调用方需要模型切换时必须直接调用本函数。
    """
    if role not in _ROLE_TO_MODEL:
        raise ValueError(f"未知的模型档位: {role}，可选 {list(_ROLE_TO_MODEL)}")

    if settings.local_llm_enabled and role == "chat" and not model_name:
        # 断网兜底：本地 llama.cpp 不校验 Key，也不支持 extra_body；
        # Agent 显式选择模型时不走本地兜底（否则等于假切换）。
        return ChatOpenAI(
            model=settings.local_llm_model,
            base_url=settings.local_llm_base_url,
            api_key="not-needed",
            temperature=temperature,
            **overrides,
        )

    resolved_api_key = api_key or settings.require_dashscope_key()
    params = {
        "model": model_name or _ROLE_TO_MODEL[role](),
        "base_url": base_url or settings.resolved_dashscope_base_url,
        "api_key": resolved_api_key,
        "temperature": temperature,
        "model_kwargs": {"extra_body": _build_extra_body(role, enable_thinking)},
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