package com.verbot.autonomy.outbox.dto;

import java.time.LocalDateTime;

/**
 * 投递箱公共视图（{@code contracts/openapi/java-api.yaml#AutonomyOutboxItem}）。
 *
 * <p>用户本人消息历史：{@code body} 是用户可见内容，可返回；<b>不暴露</b>
 * {@code user_id/dedupe_key} 等内部字段。{@code attempts/last_error} 按 K-C 报告口径
 * 保留（供 Autonomy Center 显示失败原因）。</p>
 */
public record AutonomyOutboxItem(
        Long id,
        String channel,
        String priority,
        String title,
        String body,
        String status,
        LocalDateTime nextAttemptAt,
        Long relatedTaskId,
        LocalDateTime expiresAt,
        Integer attempts,
        String lastError,
        LocalDateTime sentAt,
        LocalDateTime createdAt,
        LocalDateTime updatedAt) {
}