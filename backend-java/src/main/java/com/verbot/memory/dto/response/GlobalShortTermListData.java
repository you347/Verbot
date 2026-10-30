package com.verbot.memory.dto.response;

import java.util.List;

/**
 * 共享短期记忆列表响应 data（契约 {@code GlobalShortTermListData}）。
 *
 * @param items      时间倒序的条目（最多 limit 条）
 * @param total      当前键内条目总数（上限 20）
 * @param ttlSeconds 剩余存活秒数；-1=未设置过期，-2=键不存在
 */
public record GlobalShortTermListData(
        List<GlobalShortTermItem> items,
        Integer total,
        Integer ttlSeconds) {
}