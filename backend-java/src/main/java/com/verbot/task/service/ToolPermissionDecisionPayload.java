package com.verbot.task.service;

/**
 * Java → Python 审批回执载荷（V2-A1）。
 *
 * <p>端点：{@code POST /api/v1/tasks/{approval_task_id}/permission}（X-Internal-Key）。
 * 必须携带 {@code request_id + args_hash + policy_version + tool}（另带 run_id），
 * Python 与挂起的 Future 复核后才会放行；只带 request_id 的回执会被拒绝。</p>
 */
public record ToolPermissionDecisionPayload(
        String requestId,
        String decision,
        String tool,
        String argsHash,
        String policyVersion,
        String runId) {
}