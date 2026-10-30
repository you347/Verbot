package com.verbot.memory.dto.response;

/**
 * 共享短期记忆条目（契约 {@code GlobalShortTermItem}）。
 *
 * <p>{@code entryId} 即 Redis Hash 的字段名；{@code at} 保持 Redis 中的 ISO 8601 毫秒文本，
 * 不做时区换算，保证与 Python 写入方（{@code utc_now_iso8601_ms}）逐字一致。</p>
 *
 * @param entryId 条目标识
 * @param content 上下文纯文本
 * @param source  {@code auto_summary}（任务收尾自动写入）或 {@code manual}（用户显式追加）
 * @param at      写入时间（ISO 8601，毫秒精度，UTC）
 */
public record GlobalShortTermItem(
        String entryId,
        String content,
        String source,
        String at) {
}