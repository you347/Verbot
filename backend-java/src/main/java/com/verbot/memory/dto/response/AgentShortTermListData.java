package com.verbot.memory.dto.response;

import java.util.List;

/**
 * 私有短期记忆列表响应 data（契约 {@code AgentShortTermListData}）。
 *
 * @param items      跨工作区合并后按时间倒序的条目（最多 limit 条）
 * @param total      合并后的条目总数（上限 = 工作区数 × 50）
 * @param ttlSeconds 多键剩余存活秒数的最大值；-1=未设置过期，-2=无任何键
 */
public record AgentShortTermListData(
        List<AgentShortTermItem> items,
        Integer total,
        Integer ttlSeconds) {
}