package com.verbot.harness.dto;

import java.time.LocalDateTime;

/**
 * 公共 Job 视图（{@code JobPublic}，列表项与详情共用；contracts/openapi/java-api.yaml）。
 *
 * <p>只含短字段；<b>不出现</b> {@code worker_id/fencing_token/container_name/spool_ref/
 * lease_expires_at} 等内部字段。{@code args_preview} 也不在公共视图（参数预览只给内部通道）。</p>
 */
public record JobPublic(
        String jobId,
        Long taskId,
        String runId,
        String retryOfJobId,
        Integer retryDepth,
        Long agentId,
        String tool,
        String state,
        Integer attemptNo,
        Integer timeoutSeconds,
        Integer exitCode,
        Boolean timedOut,
        Boolean cancelled,
        Boolean truncated,
        Long stdoutBytes,
        Long stderrBytes,
        String errorCode,
        String errorMessage,
        LocalDateTime cancelRequestedAt,
        LocalDateTime createdAt,
        LocalDateTime startedAt,
        LocalDateTime finishedAt,
        LocalDateTime outputRetentionUntil) {
}