package com.verbot.memory.dto.response;

import java.time.LocalDateTime;

/**
 * 共享记忆 FULLTEXT 检索命中项（LA-2 / LA-07）。
 *
 * <p>只返回可见（approved、未删除、未过期）记忆的最小集合 + Java 权威正文 +
 * 排名/相关度；不返回 acl 等内部字段。</p>
 */
public record CallbackGlobalMemorySearchItem(
        long memoryId,
        String category,
        String content,
        int version,
        LocalDateTime validUntil,
        int rank,
        double score,
        Double utilityScore,
        String confidence,
        Boolean verified) {
}
