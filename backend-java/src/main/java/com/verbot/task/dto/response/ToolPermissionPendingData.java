package com.verbot.task.dto.response;

import java.util.Map;

/**
 * 审批请求（pending 查询 / internal 注册响应）data。
 *
 * <p>V2-A1：owner-only {@code GET /api/v1/tasks/{task_id}/permissions?status=pending}
 * 与 internal 注册端点共用；字段覆盖前端弹窗所需（request_id/tool/args/workspace_path/
 * risk/reason/expires_at/step_order），另带绑定字段供审计与调试。</p>
 *
 * <p>JSON 字段名由全局 snake_case 策略生成（{@code request_id} 等）。</p>
 */
public record ToolPermissionPendingData(
        String requestId,
        long taskId,
        long approvalTaskId,
        String runId,
        String tool,
        String risk,
        Map<String, Object> args,
        String argsHash,
        String policyVersion,
        String status,
        String decision,
        String reason,
        String lastError,
        String workspacePath,
        Integer stepOrder,
        String toolCallId,
        String expiresAt,
        String decidedAt) {
}