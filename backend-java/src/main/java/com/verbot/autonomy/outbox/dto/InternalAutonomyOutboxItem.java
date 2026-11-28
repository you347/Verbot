package com.verbot.autonomy.outbox.dto;

import java.time.LocalDateTime;

/**
 * 内部 outbox 完整视图（{@code InternalAutonomyOutboxItem}；Python 专用）。
 *
 * <p>含 {@code user_id/dedupe_key/attempts/last_error} 等内部字段，
 * <b>禁止透传给前端</b>。</p>
 */
public record InternalAutonomyOutboxItem(
        Long id,
        Long userId,
        String channel,
        String priority,
        String title,
        String body,
        String dedupeKey,
        String status,
        LocalDateTime nextAttemptAt,
        LocalDateTime expiresAt,
        Long relatedTaskId,
        Integer attempts,
        String lastError,
        LocalDateTime sentAt,
        LocalDateTime createdAt,
        LocalDateTime updatedAt) {
}