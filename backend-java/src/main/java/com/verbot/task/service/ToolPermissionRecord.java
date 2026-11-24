package com.verbot.task.service;

import java.time.LocalDateTime;

/**
 * {@code tool_permission_requests} 行（V2-A1，Java 内部使用）。
 *
 * <p>不暴露给 API；API 使用 {@code ToolPermissionPendingData}。字段与迁移脚本
 * {@code database/migrations/2026-11-26_tool_permission_requests.sql} 一一对应。</p>
 */
public record ToolPermissionRecord(
        long id,
        String requestId,
        long taskId,
        long approvalTaskId,
        long userId,
        long agentId,
        String runId,
        String tool,
        String risk,
        String argsJson,
        String argsHash,
        String policyVersion,
        String status,
        String decision,
        String reason,
        String lastError,
        String workspacePath,
        Integer stepOrder,
        String toolCallId,
        LocalDateTime expiresAt,
        Long decidedBy,
        LocalDateTime decidedAt) {

    public static final String STATUS_REQUESTED = "requested";

    public static final String STATUS_SUBMITTING = "submitting";

    public static final String STATUS_APPROVED = "approved";

    public static final String STATUS_DENIED = "denied";

    public static final String STATUS_FAILED = "failed";

    public static final String STATUS_EXPIRED = "expired";
}