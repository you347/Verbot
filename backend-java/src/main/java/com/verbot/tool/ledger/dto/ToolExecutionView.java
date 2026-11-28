package com.verbot.tool.ledger.dto;

import java.time.LocalDateTime;

/**
 * 内部逻辑执行视图（{@code ToolExecution} schema，Python 专用；禁止透传前端）。
 *
 * <p>含 {@code idempotency_key/args_hash/args_preview/error_*} 等内部字段；
 * 完整参数正文不在其中（C3-C）。</p>
 */
public record ToolExecutionView(
        String executionId,
        String idempotencyKey,
        Long taskId,
        String runId,
        Integer stepOrder,
        String toolCallId,
        String tool,
        String argsHash,
        String argsPreview,
        String retryMode,
        Integer maxAttempts,
        String state,
        Integer attemptCount,
        String resultRef,
        String errorClass,
        String errorCode,
        String errorMessage,
        LocalDateTime createdAt,
        LocalDateTime updatedAt,
        LocalDateTime finishedAt) {
}