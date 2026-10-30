package com.verbot.memory.dto.response;

/**
 * 追加共享短期记忆响应 data（契约 {@code GlobalShortTermCreateData}）。
 *
 * @param entryId 新条目标识
 * @param at      写入时间（ISO 8601，毫秒精度，UTC）
 * @param total   写入后的条目总数（已按 20 条上限淘汰）
 */
public record GlobalShortTermCreateData(
        String entryId,
        String at,
        Integer total) {
}