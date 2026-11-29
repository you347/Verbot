package com.verbot.harness.dto.internal;

import java.time.LocalDateTime;

/**
 * claim 响应（{@code InternalJobClaimData}）：含执行所需字段与 fencing 凭据。
 *
 * <p>{@code fencing_token/lease_expires_at/spool_ref} <b>只出现在内部通道</b>；公共 DTO 不含。
 * 同一 worker 重复 claim 返回同一 token（幂等），不同 worker 对已领取 Job 再 claim → 409。</p>
 */
public record InternalJobClaimData(
        String jobId,
        String state,
        Long taskId,
        String runId,
        String retryOfJobId,
        Integer retryDepth,
        Long userId,
        String tool,
        String argsHash,
        String argsPreview,
        Integer timeoutSeconds,
        String spoolRef,
        String workerId,
        String fencingToken,
        LocalDateTime leaseExpiresAt,
        Integer attemptNo) {
}