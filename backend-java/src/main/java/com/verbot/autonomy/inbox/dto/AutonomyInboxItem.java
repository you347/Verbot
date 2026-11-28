package com.verbot.autonomy.inbox.dto;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 收件箱公共视图（{@code contracts/openapi/java-api.yaml#AutonomyInboxItem}）。
 *
 * <p><b>不暴露</b> {@code user_id/claimed_by/lease_until/dedupe_key} 等内部字段；
 * {@code attempts/last_error} 供 Autonomy Center 展示失败原因（K-C 契约）。</p>
 */
public record AutonomyInboxItem(
        Long id,
        Long goalId,
        String eventType,
        String source,
        String sourceId,
        Map<String, Object> payloadJson,
        String status,
        Integer attempts,
        String lastError,
        LocalDateTime createdAt,
        LocalDateTime updatedAt,
        LocalDateTime processedAt) {
}