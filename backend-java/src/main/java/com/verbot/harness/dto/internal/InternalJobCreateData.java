package com.verbot.harness.dto.internal;

/**
 * 内部创建响应（幂等：重复 idempotency_key 返回同一 Job，不重复写事件）。
 */
public record InternalJobCreateData(
        String jobId,
        String state,
        Long userId,
        Long taskId,
        String runId,
        Integer timeoutSeconds) {
}