package com.verbot.task.service;

import java.time.LocalDateTime;
import java.util.Set;

/**
 * {@code tool_permission_requests} 行（V2-A1，Java 内部使用）。
 *
 * <p>不暴露给 API；API 使用 {@code ToolPermissionPendingData}。字段与迁移脚本
 * {@code database/migrations/2026-11-26_tool_permission_requests.sql} 一一对应；
 * R-03P 增加 {@code reason_code}（见 2026-11-27_tool_permission_reason.sql）。</p>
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
        String reasonCode,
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

    // ---- R-03P 拒绝/结束原因码（稳定枚举；旧行 NULL，approved 行 NULL） ----

    /** 用户主动拒绝。 */
    public static final String REASON_USER = "user";

    /** 等待审批超时。 */
    public static final String REASON_TIMEOUT = "timeout";

    /** 无审批人（headless 子 run 等）。 */
    public static final String REASON_NO_APPROVER = "no_approver";

    /** 审批通道不可用（注册/转发失败等）。 */
    public static final String REASON_UNAVAILABLE = "unavailable";

    /** 策略拒绝（policy ask/deny）。 */
    public static final String REASON_POLICY = "policy";

    /** 无任务上下文（fail-closed deny）。 */
    public static final String REASON_NO_CONTEXT = "no_context";

    /** 合法原因码集合（写入前白名单校验；大小写敏感）。 */
    public static final Set<String> REASON_CODES = Set.of(
            REASON_USER, REASON_TIMEOUT, REASON_NO_APPROVER,
            REASON_UNAVAILABLE, REASON_POLICY, REASON_NO_CONTEXT);
}