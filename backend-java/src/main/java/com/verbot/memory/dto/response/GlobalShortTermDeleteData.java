package com.verbot.memory.dto.response;

/**
 * 删除单条共享短期记忆响应 data（契约 {@code memoryDeleteGlobalShortTerm}）。
 *
 * @param entryId 被删除的条目标识
 * @param deleted true=确实删除；false=条目不存在或已过期
 */
public record GlobalShortTermDeleteData(
        String entryId,
        Boolean deleted) {
}