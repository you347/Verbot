package com.verbot.harness.dto.internal;

import java.time.LocalDateTime;

/**
 * 内部 Job 完整视图（{@code InternalJob}，Python 专用；contracts/openapi/java-api.yaml）。
 *
 * <p>含 {@code worker_id/fencing_token/container_name/spool_ref/lease_expires_at} 等内部字段，
 * <b>禁止</b>透传给前端/公共 DTO。内部列表按 {@code created_at ASC, job_id ASC}（先到先领）。</p>
 */
public record InternalJob(
        String jobId,
        String idempotencyKey,
        Long taskId,
        String runId,
        String retryOfJobId,
        Integer retryDepth,
        Long agentId,
        Long userId,
        String tool,
        String argsHash,
        String argsPreview,
        String state,
        Integer attemptNo,
        Integer timeoutSeconds,
        String containerName,
        String workerId,
        String fencingToken,
        LocalDateTime leaseExpiresAt,
        Integer exitCode,
        Boolean timedOut,
        Boolean cancelled,
        Boolean truncated,
        Long stdoutBytes,
        Long stderrBytes,
        String spoolRef,
        String errorCode,
        String errorMessage,
        LocalDateTime cancelRequestedAt,
        LocalDateTime createdAt,
        LocalDateTime startedAt,
        LocalDateTime finishedAt,
        LocalDateTime outputRetentionUntil) {
}