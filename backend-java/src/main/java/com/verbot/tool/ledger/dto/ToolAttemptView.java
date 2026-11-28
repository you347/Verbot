package com.verbot.tool.ledger.dto;

import java.time.LocalDateTime;

/**
 * 内部 attempt 视图（{@code ToolAttempt} schema，Python 专用；禁止透传前端）。
 *
 * <p>含 {@code worker_id/fencing_token} 等内部字段；不含参数/结果正文。</p>
 */
public record ToolAttemptView(
        String attemptId,
        String executionId,
        Integer attemptNo,
        String state,
        String workerId,
        String fencingToken,
        LocalDateTime startedAt,
        LocalDateTime finishedAt,
        Integer durationMs,
        String errorClass,
        String resultRef) {
}