"""本文件用途
------------
意图识别：把用户自然语言输入归类为执行意图，并决定命令模式（plan / goal）与拟用技能。

依据契约
--------
- ``doc/架构决策记录.md``
  - §5 边界铁律 3：Java 不做 AI 判断（意图判断属 AI 侧职责，归 Python）
  - §2 技术栈（D10）：默认 ``qwen3.8-flash``，复杂推理用质量档；P1 用 LLM，P4 换 BERT
- ``contracts/openapi/python-internal.yaml``：
  ``command_mode`` 枚举为 ``plan`` / ``goal``（TaskExecuteRequest）
- ``contracts/ws/events.md`` §5.5：``plan`` 模式下需生成计划并发 ``plan_review`` 事件待用户确认
- ``doc/电子规划/p1/P1落地设计.md`` §5.2（图结构 intent 节点）/ §5.3（LLM 调用约定、解析失败兜底）/
  §9.2（错误码映射：上游失败 → ``UpstreamError``，50001 + http 502）

主要责任模块
------------
core 层；由 ``app/core/orchestrator.py`` 在任务启动阶段调用。

模式说明
--------
- ``plan``：先规划再执行 —— 生成步骤列表，经 ``plan_review`` 事件请用户确认后再跑。
- ``goal``：直接执行 —— 以目标为导向，边思考边推进（仍会发 ``task_progress``）。

实现说明（P1，2026-10-06）
------------------------
1. 结构化输出：**选用 ``with_structured_output(schema, method="function_calling", include_raw=True)``**
   （依据 P1落地设计 §5.3「必须在代码注释里写明选了哪种」）。
   实测（langchain-openai 1.4.1 + 百炼）：``function_calling`` 由 Tool Calls 承载 schema，
   能对 ``command_mode`` / ``intent`` 下发枚举约束，返回可直接解析的实例；
   ``method="json_mode"`` 虽可用但**不下发枚举**，实测模型会返回越界取值（如 command_mode="query"），
   故作为可选降级由 ``_STRUCTURED_METHOD`` 常量控制，不默认启用。
   ``include_raw=True`` 使解析失败以 ``parsing_error`` 形式返回而不抛异常，便于「重试 1 次 → 降级」。
2. 模型档位：默认 ``chat``（= settings.bailian_model）；仅当输入判定为多步 / 复杂时升级 ``reasoning``
   （规则见 ``_select_model_role``）。不在业务代码硬编码模型名，统一走 ``app.core.llm.build_chat_model``。
3. 思考模式：**本层不传 ``enable_thinking``** —— ``app/core/llm.py`` 已对非 reasoning 档硬关闭。
4. 温度：意图分类需稳定可复现，固定低值 ``_INTENT_TEMPERATURE``（≤0.3），不用 llm.py 的默认 0.7。
5. 技能双重过滤：候选集 = ``registry.list_enabled()`` ∩ ``agent_config.tools``（Prompt 约束），
   模型返回后再过滤一次并经 ``sandbox_guard.guard_tools`` 兜底（防幻觉技能名与门禁工具）。
6. 解析失败兜底：重试 1 次（附「上次输出不合法」提示）→ 仍失败则降级为纯问答分支
   （``goal`` / ``chitchat`` / ``confidence=0.0`` / 空技能），**绝不抛异常中断链路、绝不伪造高置信度**。
7. 上游彻底失败（网络 / 额度 / 密钥缺失）→ 抛 ``UpstreamError``（50001，http 502），不吞掉。

注意
----
``app.core.llm`` 依赖 ``langchain-openai``，必须在**函数内部**导入，
保证未安装该依赖时本模块仍可被导入（测试与自检会导入它）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Literal, Optional, get_args

from pydantic import BaseModel, Field

from app.schemas.common import ApiError, ErrorCode
from app.core.network_retry import ainvoke_with_retry
from app.schemas.internal import AgentConfig, CommandMode

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 上游异常（UpstreamError）
# ---------------------------------------------------------------------------
# ``UpstreamError`` 按 P1落地设计 §9.2 / §740 应由 T1 在 ``app/schemas/common.py`` 新增
# （50001 + http 502）。T1 尚未交付时在此兜底定义，避免本任务被阻塞；
# 一旦 common.py 提供该类，下面的导入即生效、本地定义自动不再创建。
try:  # pragma: no cover - 依 T1 是否已合并而走不同分支
    from app.schemas.common import UpstreamError  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover

    class UpstreamError(ApiError):  # type: ignore[no-redef]
        """上游百炼调用失败（网络 / 额度 / 密钥）。

        复用冻结码 ``INTERNAL_ERROR``(50001)，``http_status=502``，
        与「自身未实现」的 ``NotImplementedYetError``(501) 区分开（P1落地设计 §9.2）。
        """

        def __init__(self, message: str) -> None:
            super().__init__(ErrorCode.INTERNAL_ERROR, message, http_status=502)


# ---------------------------------------------------------------------------
# 命令模式
# ---------------------------------------------------------------------------
#: 命令模式枚举（与契约一致）
COMMAND_MODES: tuple[CommandMode, ...] = ("plan", "goal")

#: 模式语义说明（供实现与文档复用）
COMMAND_MODE_DESCRIPTION: dict[str, str] = {
    "plan": "先生成执行计划，经用户确认（plan_review）后再执行",
    "goal": "以目标为导向直接执行，边思考边推进",
}


# ---------------------------------------------------------------------------
# 意图标签集（固定且有限，下游 orchestrator 依此路由）
# ---------------------------------------------------------------------------
#: 固定意图标签（不允许模型自由发挥；语义说明见 app/core/prompts/intent.py）
IntentLabel = Literal[
    "file_query",
    "file_read",
    "file_write",
    "web_query",
    "system_query",
    "chitchat",
    "complex_task",
]

#: 全部意图标签（顺序与 Literal 一致）
INTENT_LABELS: tuple[str, ...] = get_args(IntentLabel)

#: 标签 → 倾向触发的 plan 模式（仅作参考；最终由模型的 command_mode 决定）
INTENT_PREFERS_PLAN: frozenset[str] = frozenset({"complex_task", "file_write"})


# ---------------------------------------------------------------------------
# 内部常量
# ---------------------------------------------------------------------------
#: 意图分类温度（低值，稳定可复现；不得使用 llm.py 默认的 0.7）
_INTENT_TEMPERATURE = 0.1

#: 结构化输出方式（function_calling / json_mode / json_schema）
_STRUCTURED_METHOD = "function_calling"

#: 解析失败最大尝试次数（首次 + 重试 1 次）
_MAX_ATTEMPTS = 2

#: 判定「复杂输入 → 升级 reasoning 档」的字符长度阈值
_REASONING_LENGTH_THRESHOLD = 60

#: 流程/多步指示词（命中 ≥2 个即视为多步任务，升级 reasoning）
_SEQUENCE_MARKERS: tuple[str, ...] = (
    "先", "再", "然后", "接着", "之后", "最后", "第一步", "第二步",
    "step", "then",
)

#: 降级为纯问答分支时的固定取值
_DEGRADED_INTENT: str = "chitchat"
_DEGRADED_CONFIDENCE: float = 0.0


@dataclass
class IntentResult:
    """意图识别结果。"""

    command_mode: CommandMode
    intent: str
    confidence: float = 0.0
    suggested_skills: list[str] = field(default_factory=list)
    requires_plan_review: bool = False


class _IntentLLMOutput(BaseModel):
    """LLM 结构化输出 schema（经 ``with_structured_output`` 约束）。

    字段对应 T3 卡「动作」第 5 条：intent / command_mode / confidence /
    suggested_skills / reasoning(可选)。
    ``requires_plan_review`` 不交给模型，由 ``classify`` 依 ``command_mode`` 计算。
    """

    command_mode: CommandMode = Field(description="命令模式：plan 或 goal")
    intent: IntentLabel = Field(description="意图标签，必须取自固定标签集")
    confidence: float = Field(description="置信度 0.0~1.0（模型自评，仅供参考）", ge=0.0, le=1.0)
    suggested_skills: list[str] = Field(
        default_factory=list,
        description="候选技能集中真正需要的子集（不得编造技能名）",
    )
    reasoning: str = Field(default="", description="一句话判断依据（可选）")


# ---------------------------------------------------------------------------
# 技能候选集：计算 + 双重过滤
# ---------------------------------------------------------------------------
def _collect_candidate_skills(agent_config: Optional[AgentConfig]) -> list[str]:
    """取「工具注册表已启用工具」与「Agent 绑定技能」的交集（候选集）。

    - ``agent_config is None`` → 退化为 ``registry.list_enabled()`` 的全部 code
      （T3 卡「已知陷阱」第 11 条：不得抛 AttributeError）。
    - ``agent_config`` 非空 → 取 ``enabled ∩ {s.skill_code}``；若该 Agent 未绑定技能则为空。

    ``list_enabled()`` 已过滤 P0/P1 门禁工具（``code_exec`` / ``shell_exec``）。
    """
    # 函数内部导入，避免未安装依赖时本模块导入即失败
    from app.tools.registry import get_tool_registry  # noqa: WPS433

    registry = get_tool_registry()
    enabled_codes = {spec.code for spec in registry.list_enabled()}
    if agent_config is None:
        return sorted(enabled_codes)
    tool_codes = {t.tool_code for t in agent_config.tools}
    return sorted(enabled_codes & tool_codes)


def _filter_skills(suggested: list[str], candidates: list[str]) -> list[str]:
    """对模型返回的技能做第二次过滤（防幻觉 + 门禁兜底）。

    候选集已在 ``_collect_candidate_skills`` 中过 ``list_enabled()``；
    此处先按候选集白名单过滤，再经 ``guard_tools`` 作为安全网（fail-closed：
    命中门禁即整体清空）。
    """
    candidate_set = set(candidates)
    seen: set[str] = set()
    filtered: list[str] = []
    for code in suggested:
        if code in candidate_set and code not in seen:
            seen.add(code)
            filtered.append(code)

    if not filtered:
        return []

    from app.safety.sandbox_guard import guard_tools  # noqa: WPS433

    try:
        guard_tools(filtered)
    except Exception as exc:  # noqa: BLE001 - fail-closed，命中门禁即清空
        logger.warning("意图识别：拟用技能命中门禁，已清空：%s", exc)
        return []
    return filtered


# ---------------------------------------------------------------------------
# 模型档位升级判断
# ---------------------------------------------------------------------------
def _select_model_role(input_text: str, explicit_command_mode: Optional[CommandMode]) -> str:
    """判定用 chat 还是 reasoning 档。

    升级条件（任一命中即 reasoning）：
    - Java 显式指定 ``plan``（多步任务，直接判为复杂）；
    - 输入长度 ≥ ``_REASONING_LENGTH_THRESHOLD``；
    - 命中 ≥2 个流程指示词（``_SEQUENCE_MARKERS``，如「先…再…然后…」）。

    否则用轻量的 ``chat`` 档（意图分类默认轻量任务，见 T3 卡「已知陷阱」第 2 条）。
    """
    if explicit_command_mode == "plan":
        return "reasoning"
    text = input_text.strip()
    marker_hits = sum(1 for marker in _SEQUENCE_MARKERS if marker in text)
    if len(text) >= _REASONING_LENGTH_THRESHOLD or marker_hits >= 2:
        return "reasoning"
    return "chat"


def _agent_background(agent_config: Optional[AgentConfig]) -> str:
    """取可用于 Prompt 的 Agent 背景；**只取 system_prompt**，不含敏感配置。"""
    if agent_config is None:
        return ""
    return agent_config.system_prompt or ""


# ---------------------------------------------------------------------------
# LLM 调用与解析
# ---------------------------------------------------------------------------
async def _invoke_intent_llm(system_prompt: str, user_text: str, role: str) -> object:
    """调用 LLM 做结构化意图识别，返回 ``include_raw`` 结果（dict 或原始对象）。

    依赖 ``langchain-openai`` 与 ``langchain-core``，均在函数内部导入。
    """
    from app.core.llm import build_chat_model  # noqa: WPS433
    from langchain_core.messages import HumanMessage, SystemMessage  # noqa: WPS433

    model = build_chat_model(role, temperature=_INTENT_TEMPERATURE)
    structured = model.with_structured_output(
        _IntentLLMOutput,
        method=_STRUCTURED_METHOD,
        include_raw=True,
    )
    return await ainvoke_with_retry(
        structured,
        [SystemMessage(content=system_prompt), HumanMessage(content=user_text)],
        operation_name="意图识别",
    )


def _extract_parsed(raw: object) -> tuple[Optional[_IntentLLMOutput], Optional[BaseException]]:
    """从 ``include_raw`` 结果中取出解析后的对象与解析错误。"""
    if isinstance(raw, dict):
        return raw.get("parsed"), raw.get("parsing_error")  # type: ignore[return-value]
    return raw, None  # type: ignore[return-value]


def _degraded_result(explicit_command_mode: Optional[CommandMode], *, reason: str) -> IntentResult:
    """降级为纯问答分支（不抛异常、不伪造高置信度）。"""
    logger.warning("意图识别降级为纯问答分支：%s", reason)
    mode: CommandMode = explicit_command_mode or "goal"
    return IntentResult(
        command_mode=mode,
        intent=_DEGRADED_INTENT,
        confidence=_DEGRADED_CONFIDENCE,
        suggested_skills=[],
        requires_plan_review=(mode == "plan"),
    )


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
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
            ``None`` 时候选集退化为 ``registry.list_enabled()``。
        explicit_command_mode: Java 显式指定的模式；给出时**不再做自然语言模式判断**，
            但仍会调 LLM 提取意图标签与拟用技能。

    Returns:
        IntentResult: 命令模式、意图标签、置信度与拟用技能。

    降级策略：
        LLM 输出连续 ``_MAX_ATTEMPTS`` 次无法解析 → 降级为纯问答分支
        （``goal`` / ``intent="chitchat"`` / ``confidence=0.0`` / 空技能），不抛异常。
        上游调用彻底失败（网络 / 额度 / 密钥）→ 抛 ``UpstreamError``(50001, http 502)。
    """
    stripped = (input_text or "").strip()
    if not stripped:
        return _degraded_result(explicit_command_mode, reason="空输入")

    candidate_skills = _collect_candidate_skills(agent_config)
    role = _select_model_role(stripped, explicit_command_mode)
    background = _agent_background(agent_config)

    logger.info(
        "意图识别开始：input_len=%d role=%s explicit_mode=%s candidate_skills=%d",
        len(stripped), role, explicit_command_mode, len(candidate_skills),
    )

    last_error = ""
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        from app.core.prompts.intent import build_intent_system_prompt  # noqa: WPS433

        system_prompt = build_intent_system_prompt(
            candidate_skills=candidate_skills,
            agent_system_prompt=background,
            retry_hint=attempt > 1,
        )

        try:
            raw = await _invoke_intent_llm(system_prompt, stripped, role)
        except Exception as exc:  # noqa: BLE001 - 上游失败不吞，转 UpstreamError
            logger.warning(
                "意图识别上游调用失败：attempt=%d role=%s err=%s",
                attempt, role, type(exc).__name__,
            )
            raise UpstreamError(
                f"意图识别上游 LLM 调用失败：{type(exc).__name__}"
            ) from exc

        parsed, parse_error = _extract_parsed(raw)
        if parse_error is not None or parsed is None:
            last_error = str(parse_error) if parse_error is not None else "空解析结果"
            logger.warning(
                "意图识别结构化输出解析失败：attempt=%d err=%s",
                attempt, last_error[:120],
            )
            continue

        if explicit_command_mode is not None:
            command_mode: CommandMode = explicit_command_mode
        else:
            command_mode = parsed.command_mode

        suggested_skills = _filter_skills(list(parsed.suggested_skills), candidate_skills)
        logger.info(
            "意图识别完成：role=%s intent=%s command_mode=%s confidence=%.2f "
            "suggested_skills=%s degraded=False",
            role, parsed.intent, command_mode, float(parsed.confidence), suggested_skills,
        )
        return IntentResult(
            command_mode=command_mode,
            intent=parsed.intent,
            confidence=float(parsed.confidence),
            suggested_skills=suggested_skills,
            requires_plan_review=(command_mode == "plan"),
        )

    return _degraded_result(
        explicit_command_mode,
        reason=f"连续 {_MAX_ATTEMPTS} 次解析失败：{last_error[:80]}",
    )


__all__ = [
    "COMMAND_MODES",
    "COMMAND_MODE_DESCRIPTION",
    "INTENT_LABELS",
    "INTENT_PREFERS_PLAN",
    "IntentLabel",
    "IntentResult",
    "UpstreamError",
    "classify",
]