package com.verbot.autonomy.inbox.dto;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 内部 inbox 完整视图（{@code InternalAutonomyInboxItem}；Python 专用）。
 *
 * <p>含 {@code claimed_by/lease_until/dedupe_key} 等内部字段，<b>禁止透传给前端</b>。</p>
 */
public record InternalAutonomyInboxItem(
        Long id,
        Long userId,
        Long goalId,
        String eventType,
        String source,
        String sourceId,
        Map<String, Object> payloadJson,
        String dedupeKey,
        String status,
        LocalDateTime availableAt,
        String claimedBy,
        LocalDateTime leaseUntil,
        Integer attempts,
        String lastError,
        LocalDateTime createdAt,
        LocalDateTime updatedAt,
        LocalDateTime processedAt) {
}