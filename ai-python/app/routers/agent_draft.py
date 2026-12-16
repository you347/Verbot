"""本文件用途
------------
Java → Python 内部接口：**自然语言 → 结构化 Agent 定义草稿**（M1-B）。

依据契约
--------
- ``contracts/openapi/java-api.yaml`` → ``/api/v1/agents/draft``（operationId ``agentDraft``）
  与 ``AgentDraftRequest`` / ``AgentDraftDefinition`` / ``AgentDraftResponse``。
  **仅草稿、不落库**；LLM 失败返回兜底草稿（``fallback=true``），不阻塞创建。
- 提示词模板与结构化 Schema：``app/core/prompts/agent_define.py``（M1-B）。
- 鉴权：与其余内部接口一致，``X-Internal-Key``（复用 ``app.routers.internal.require_internal_callback_key``）。

边界说明
--------
- 本接口**不落库**（草稿由前端预览/编辑后再走 ``POST /api/v1/agents`` 保存）；
- Python 不做身份认证，信任 Java 侧已鉴权的调用。

实现说明
--------
- 结构化输出：``with_structured_output(AgentDraftDefinition, method="function_calling",
  include_raw=True)``（与 ``app/core/intent.py`` 一致，实测与百炼 Tool Calls 兼容）。
- 温度：低值 ``_DRAFT_TEMPERATURE``（稳定复现），不用 ``llm.py`` 默认 0.7。
- 失败兜底：解析失败重试 1 次 → 仍失败返回兜底草稿；LLM 上游失败同样兜底，
  **绝不抛异常中断创建**（M1-B 陷阱③）。
"""

from __future__ import annotations

import logging
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.prompts.agent_define import (
    AgentDraftDefinition,
    build_agent_define_system_prompt,
    build_fallback_draft,
    normalize_draft,
)
from app.routers.internal import require_internal_callback_key
from app.core.network_retry import ainvoke_with_retry
from app.schemas.common import InternalResponse

logger = logging.getLogger(__name__)

#: 生成温度（低值，便于稳定复现；不使用 llm.py 默认的 0.7）
_DRAFT_TEMPERATURE = 0.2

#: 结构化输出方式（与 app/core/intent.py 保持一致）
_STRUCTURED_METHOD = "function_calling"

#: 生成失败最大尝试次数（首次 + 重试 1 次）
_MAX_ATTEMPTS = 2


class AgentDraftRequest(BaseModel):
    """自然语言生成 Agent 定义草稿请求体（契约 AgentDraftRequest）。"""

    description: str = Field(min_length=1, description="自然语言描述（中/英文）")
    language: Optional[Literal["zh", "en"]] = Field(
        default=None, description="描述语言（可选，用于输出本地化）"
    )


router = APIRouter(
    prefix="/api/v1",
    tags=["internal"],
    dependencies=[Depends(require_internal_callback_key)],
)


def _extract_parsed(raw: object) -> tuple[Optional[AgentDraftDefinition], Optional[BaseException]]:
    """从 ``include_raw`` 结果中取出解析后的对象与解析错误。"""
    if isinstance(raw, dict):
        return raw.get("parsed"), raw.get("parsing_error")  # type: ignore[return-value]
    return raw, None  # type: ignore[return-value]


async def _invoke_draft_llm(system_prompt: str, user_text: str, role: str) -> object:
    """调用 LLM 做结构化生成，返回 ``include_raw`` 结果（dict 或原始对象）。

    依赖 ``langchain-openai`` / ``langchain-core``，均在函数内部导入。
    """
    from app.core.llm import build_chat_model  # noqa: WPS433
    from langchain_core.messages import HumanMessage, SystemMessage  # noqa: WPS433

    model = build_chat_model(role, temperature=_DRAFT_TEMPERATURE)
    structured = model.with_structured_output(
        AgentDraftDefinition,
        method=_STRUCTURED_METHOD,
        include_raw=True,
    )
    return await ainvoke_with_retry(
        structured,
        [SystemMessage(content=system_prompt), HumanMessage(content=user_text)],
        operation_name="智能体草稿",
    )


async def generate_agent_draft(
    description: str,
    language: Optional[str] = None,
    *,
    role: Literal["chat", "reasoning"] = "chat",
) -> tuple[AgentDraftDefinition, bool]:
    """自然语言 → 结构化 Agent 定义草稿（M1-B 主入口）。

    Returns:
        ``(draft, fallback)``：结构化定义草稿，以及是否走了兜底
        （LLM 失败 / 输出连续不可解析时为 ``True``）。

    行为约定（M1-B 陷阱②③）：
    - 输出**必定**包含输入/输出 JSON Schema（模型缺失则兜底填充）；
    - LLM 失败或连续解析失败 → 返回**兜底草稿**，**绝不抛异常中断创建**。
    """
    text = (description or "").strip()
    if not text:
        return build_fallback_draft(description or "", language), True

    last_error = ""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        system_prompt = build_agent_define_system_prompt(
            text, language=language, retry_hint=attempt > 1
        )
        try:
            raw = await _invoke_draft_llm(system_prompt, text, role)
        except Exception as exc:  # noqa: BLE001 - LLM 失败须兜底，不阻塞创建
            logger.warning(
                "自然语言创建 Agent：LLM 调用失败，转兜底：attempt=%d role=%s err=%s",
                attempt, role, type(exc).__name__,
            )
            return build_fallback_draft(text, language), True

        parsed, parse_error = _extract_parsed(raw)
        if parse_error is not None or parsed is None:
            last_error = str(parse_error) if parse_error is not None else "空解析结果"
            logger.warning(
                "自然语言创建 Agent：结构化解析失败：attempt=%d err=%s",
                attempt, last_error[:120],
            )
            continue

        normalized = normalize_draft(parsed, text)
        logger.info(
            "自然语言创建 Agent：生成成功 role=%s name=%s capabilities=%d fallback=False",
            role, normalized.name, len(normalized.capabilities),
        )
        return normalized, False

    logger.warning(
        "自然语言创建 Agent：连续 %d 次解析失败，转兜底：%s", _MAX_ATTEMPTS, last_error[:80]
    )
    return build_fallback_draft(text, language), True


@router.post(
    "/agents/draft",
    response_model=InternalResponse,
    summary="自然语言生成 Agent 结构化定义草稿（仅草稿，不落库）",
)
async def draft_agent(payload: AgentDraftRequest) -> InternalResponse:
    """接收自然语言描述，返回结构化 Agent 定义草稿（不落库）。"""
    logger.info(
        "收到 Agent 草稿生成请求：desc_len=%d language=%s",
        len(payload.description), payload.language,
    )
    draft, fallback = await generate_agent_draft(payload.description, payload.language)
    data: dict[str, Any] = {"draft": draft.model_dump(), "fallback": fallback}
    return InternalResponse(data=data)


__all__ = ["AgentDraftRequest", "draft_agent", "generate_agent_draft", "router"]