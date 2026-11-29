package com.verbot.harness.dto.internal;

/**
 * 内部创建响应（幂等：重复 idempotency_key 返回同一 Job，不重复写事件）。
 *
 * <p>{@code created} 是 H2-03 / L2 的 additive 字段：{@code true}=本次确实新建；
 * {@code false}=幂等命中，返回的是已存在的 Job（可能仍在排队，也可能已终态）。
 * 调用方据此区分文案，不再把「命中去重」说成「已创建」。旧客户端忽略该字段即可
 * （缺省 {@code true} 不改变既有行为）。</p>
 */
public record InternalJobCreateData(
        String jobId,
        String state,
        Long userId,
        Long taskId,
        String runId,
        Integer timeoutSeconds,
        boolean created) {
}
