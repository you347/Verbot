"""会话上下文压缩（手动触发；规则优先 + LLM 兜底）。

背景
----
模型每轮真正看到的是 Redis 私有短期记忆里的最近 12 条（``SHORT_TERM_CONTEXT_MESSAGES``），
而 :mod:`app.context.compression` / :mod:`app.context.budget` 的压缩是「每次调用前现算、用完即弃」。
本模块把压缩**落下来**：把更早的消息压成一段结构化摘要，写进
Redis 单键（``...:summary``，7 天 TTL）与 ``session_context_summaries`` 表，
并把短期记忆重写为「最近 N 条原文」，让后续每一轮都真的变小。

策略（混合）
------------
1. 规则裁剪：确定性拼接「会话目标 / 关键内容 / 最近结论」，零 IO、零模型；
2. 规则产物仍过大（> ``LLM_SUMMARY_TRIGGER_TOKENS``）时调一次模型生成结构化摘要；
   模型不可用 / 超时 / 报错一律回落到规则产物（fail-open，绝不阻断会话）；
3. 重写短期记忆：保留最近 ``keep_recent`` 条原文，其余移除；摘要单独存键。

边界
----
- 只接受 user/assistant 两种角色的短期记忆条目（与读写路径一致）；
- 消息太少（≤ ``keep_recent``）时不压缩，直接报「无需压缩」；
- 不触碰 MySQL 里的会话消息（前端展示与审计仍看全量记录）。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from app.context.budget import estimate_text_tokens
from app.schemas.common import ApiError, ErrorCode

logger = logging.getLogger(__name__)

#: 压缩后保留的最近原文条数。取 4 而不是 8：模型可见窗口只有 12 条，
#: 保留太多会让「摘要 + 保留」比压缩前更长（见 compact_session 的收益闸门）。
DEFAULT_KEEP_RECENT = 4
#: 规则摘要超过该 token 数才值得再调一次模型
LLM_SUMMARY_TRIGGER_TOKENS = 1_200
#: 单条消息在规则摘要里的截断长度
RULE_HEAD_CHARS = 80
#: 规则摘要最多保留的历史条目数
RULE_MAX_LINES = 6
#: 模型摘要的超时（秒）
LLM_SUMMARY_TIMEOUT_SECONDS = 30.0
#: 写进上下文时的摘要前缀（与 compression 的标记区分开）
SUMMARY_PREFIX = "〔会话摘要〕"

_SUMMARY_SYSTEM_PROMPT = (
    "你是会话上下文压缩器。把给定的历史对话压成结构化中文摘要，供后续轮次直接复用。\n"
    "要求：\n"
    "1. 只保留事实与决定，不写寒暄、不复述原文；\n"
    "2. 按「会话目标 / 已完成 / 关键事实 / 未决问题」四段输出，每段不超过 3 条；\n"
    "3. 总长度不超过 500 字；\n"
    "4. 信息不足以填某段时写「无」，不要编造。"
)


@dataclass(frozen=True)
class CompactResult:
    """压缩结果（同时用于接口返回与事件/日志）。"""

    session_id: str
    strategy: str
    before_tokens: int
    after_tokens: int
    source_messages: int
    kept_messages: int
    summary: str
    model: Optional[str] = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "strategy": self.strategy,
            "before_tokens": int(self.before_tokens),
            "after_tokens": int(self.after_tokens),
            "source_messages": int(self.source_messages),
            "kept_messages": int(self.kept_messages),
            "model": self.model,
        }


def _clip(text: str, limit: int) -> str:
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit] + "…"


def _rules_summary(older: list[dict[str, str]]) -> str:
    """确定性摘要：会话目标 + 关键内容（逐条截断）+ 最近结论。"""
    if not older:
        return ""
    users = [m for m in older if m.get("role") == "user"]
    assistants = [m for m in older if m.get("role") == "assistant"]
    lines: list[str] = [f"会话目标：{_clip(users[0].get('content', ''), 200) if users else '无'}"]
    if len(older) > 2:
        lines.append(f"覆盖消息：{len(older)} 条（用户 {len(users)} / 助手 {len(assistants)}）")
    picked = older[-RULE_MAX_LINES:] if len(older) > RULE_MAX_LINES else older
    if picked:
        lines.append("关键内容：")
        for item in picked:
            who = "用户" if item.get("role") == "user" else "助手"
            lines.append(f"- {who}：{_clip(item.get('content', ''), RULE_HEAD_CHARS)}")
    if assistants:
        lines.append(f"最近结论：{_clip(assistants[-1].get('content', ''), 300)}")
    return "\n".join(lines)


def _render_for_llm(older: list[dict[str, str]]) -> str:
    chunks: list[str] = []
    for item in older:
        who = "用户" if item.get("role") == "user" else "助手"
        chunks.append(f"[{who}] {_clip(item.get('content', ''), 800)}")
    return "\n".join(chunks)


async def _llm_summary(older: list[dict[str, str]]) -> tuple[Optional[str], Optional[str]]:
    """调一次模型生成摘要；任何失败返回 (None, None)，由调用方回落规则摘要。"""
    try:
        from langchain_core.messages import HumanMessage, SystemMessage  # noqa: WPS433

        from app.core.llm import build_chat_model  # noqa: WPS433

        model = build_chat_model("chat", temperature=0.2)
        messages = [
            SystemMessage(content=_SUMMARY_SYSTEM_PROMPT),
            HumanMessage(content=_render_for_llm(older)),
        ]
        response = await asyncio.wait_for(
            model.ainvoke(messages), timeout=LLM_SUMMARY_TIMEOUT_SECONDS
        )
        content = getattr(response, "content", "")
        text = content if isinstance(content, str) else str(content)
        text = text.strip()
        if not text:
            return None, None
        name = str(getattr(model, "model_name", "") or getattr(model, "model", "") or "") or None
        return text, name
    except Exception as exc:  # noqa: BLE001 - 摘要失败必须回落规则产物
        logger.warning("会话摘要模型调用失败，回落规则摘要：%s", type(exc).__name__)
        return None, None


async def _persist_summary(
    *,
    session_id: str,
    user_id: int,
    agent_id: int,
    result: CompactResult,
) -> None:
    """upsert 到 ``session_context_summaries``（权威副本；Redis 只做读取加速）。"""
    from sqlalchemy import text  # noqa: WPS433

    from app.core.memory import get_engine  # noqa: WPS433

    sql = text(
        """
        INSERT INTO session_context_summaries
            (session_id, user_id, agent_id, content, strategy,
             before_tokens, after_tokens, source_messages, kept_messages, model)
        VALUES
            (:session_id, :user_id, :agent_id, :content, :strategy,
             :before_tokens, :after_tokens, :source_messages, :kept_messages, :model)
        ON DUPLICATE KEY UPDATE
            content = VALUES(content),
            strategy = VALUES(strategy),
            before_tokens = VALUES(before_tokens),
            after_tokens = VALUES(after_tokens),
            source_messages = VALUES(source_messages),
            kept_messages = VALUES(kept_messages),
            model = VALUES(model)
        """
    )
    with get_engine().begin() as conn:
        conn.execute(
            sql,
            {
                "session_id": session_id,
                "user_id": int(user_id),
                "agent_id": int(agent_id),
                "content": result.summary,
                "strategy": result.strategy,
                "before_tokens": int(result.before_tokens),
                "after_tokens": int(result.after_tokens),
                "source_messages": int(result.source_messages),
                "kept_messages": int(result.kept_messages),
                "model": result.model,
            },
        )


async def compact_session(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
    keep_recent: int = DEFAULT_KEEP_RECENT,
) -> CompactResult:
    """压缩指定会话的短期记忆（带会话锁）。

    2026-12-16 修复（P1-2）：同一会话的压缩必须串行，否则两个请求会各自读到旧列表、
    各自 delete+rpush，后写者把前者的摘要/保留消息覆盖掉。锁按
    ``session:agent:{user}:{agent}:s:{sid}:compact-lock`` 分桶，TTL 120s，
    释放时 Lua 比对 token，避免误删别人的锁。
    """
    if not session_id:
        raise ApiError(ErrorCode.PARAM_INVALID, "session_id 不能为空", http_status=400)

    from app.core.state import (  # noqa: WPS433 - 延迟导入避免循环
        acquire_session_compact_lock,
        release_session_compact_lock,
    )

    token = uuid.uuid4().hex
    try:
        acquired = await acquire_session_compact_lock(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
            token=token,
        )
    except Exception as exc:  # noqa: BLE001 - 锁依赖 Redis，不可用时明确报错而不是并发覆盖
        raise ApiError(
            ErrorCode.INTERNAL_ERROR,
            "会话压缩锁不可用，请稍后重试",
            http_status=503,
        ) from exc
    if not acquired:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            "该会话正在压缩，请稍后重试",
            http_status=409,
        )
    try:
        return await _compact_session_locked(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
            keep_recent=keep_recent,
        )
    finally:
        await release_session_compact_lock(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
            token=token,
        )


async def _compact_session_locked(
    *,
    user_id: int,
    agent_id: int,
    session_id: str,
    keep_recent: int = DEFAULT_KEEP_RECENT,
) -> CompactResult:
    """压缩主体（调用方必须已持有会话锁）。"""
    if keep_recent < 0:
        raise ApiError(ErrorCode.PARAM_INVALID, "keep_recent 不能为负", http_status=400)

    from app.core.state import (  # noqa: WPS433 - 延迟导入避免循环
        list_short_term_memories,
        rewrite_short_term_memories,
        set_session_summary,
    )

    items = await list_short_term_memories(
        user_id=user_id, agent_id=agent_id, session_id=session_id
    )
    messages = [
        {"role": str(item.get("role")), "content": str(item.get("content"))}
        for item in items
        if item.get("role") in ("user", "assistant") and str(item.get("content") or "").strip()
    ]
    if len(messages) <= keep_recent:
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"上下文还很短（{len(messages)} 条），无需压缩",
            http_status=400,
        )

    if keep_recent > 0:
        older = messages[:-keep_recent]
        recent = messages[-keep_recent:]
    else:
        older = messages
        recent = []
    before_tokens = estimate_text_tokens("\n".join(m["content"] for m in messages))

    summary = _rules_summary(older)
    strategy = "rules"
    model_name: Optional[str] = None
    if estimate_text_tokens(summary) > LLM_SUMMARY_TRIGGER_TOKENS:
        llm_text, model_name = await _llm_summary(older)
        if llm_text:
            summary = llm_text
            strategy = "llm"
    if not summary:
        summary = f"更早的 {len(older)} 条对话已省略。"

    after_tokens = estimate_text_tokens(
        "\n".join([summary] + [m["content"] for m in recent])
    )
    # 收益闸门：摘要比原文还长（短会话 / 规则摘要重复原文）时拒绝改写，
    # 否则「压缩」反而让下一轮上下文更大。
    if after_tokens >= int(before_tokens * 0.95):
        raise ApiError(
            ErrorCode.PARAM_INVALID,
            f"压缩收益不足（{before_tokens} → {after_tokens} token），暂不改写上下文",
            http_status=400,
        )
    result = CompactResult(
        session_id=session_id,
        strategy=strategy,
        before_tokens=before_tokens,
        after_tokens=after_tokens,
        source_messages=len(older),
        kept_messages=len(recent),
        summary=summary,
        model=model_name,
    )

    # 先写权威副本，再改 Redis：DB 失败直接报错，避免出现「上下文已变但无审计」。
    await _persist_summary(
        session_id=session_id, user_id=user_id, agent_id=agent_id, result=result
    )
    await rewrite_short_term_memories(
        user_id=user_id, agent_id=agent_id, session_id=session_id, entries=recent
    )
    await set_session_summary(
        user_id=user_id, agent_id=agent_id, session_id=session_id, content=summary
    )
    logger.info(
        "会话压缩完成：session=%s strategy=%s before=%s after=%s dropped=%s kept=%s",
        session_id,
        strategy,
        before_tokens,
        after_tokens,
        result.source_messages,
        result.kept_messages,
    )
    return result


__all__ = [
    "CompactResult",
    "DEFAULT_KEEP_RECENT",
    "SUMMARY_PREFIX",
    "compact_session",
]
