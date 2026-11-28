package com.verbot.task.dto.response;

import com.fasterxml.jackson.annotation.JsonInclude;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 内部授权只读复核响应（R-12J，Python -> Java，X-Internal-Key）。
 *
 * <p>端点：{@code GET /api/v1/internal/tasks/{task_id}/mandates/{mandate_id}}。
 * 字段冻结为 {@code active / revoked / policy_version / scope / revoked_at}；
 * {@code scope} 只包含 {@code workspace_path / allowed_tools}，不含
 * {@code scope_json} 的其他内容，也不返回任何密钥。</p>
 *
 * <p>JSON 字段名由全局 snake_case 策略生成（{@code policy_version}、{@code revoked_at}、
 * {@code scope.workspace_path}、{@code scope.allowed_tools}）。</p>
 *
 * @param active        授权仍有效（{@code task_mandates.revoked_at IS NULL}）
 * @param revoked       授权已撤销（{@code revoked_at IS NOT NULL}），与 active 互补
 * @param policyVersion 签发时的策略版本（{@code task_mandates.policy_version}）
 * @param scope         只读范围投影
 * @param revokedAt     撤销时间；未撤销为 null
 */
public record InternalMandateStatusData(
        boolean active,
        boolean revoked,
        String policyVersion,
        Scope scope,
        @JsonInclude(JsonInclude.Include.ALWAYS) LocalDateTime revokedAt) {

    /** 范围投影（只给 Python 复核所需的两个字段）。 */
    public record Scope(String workspacePath, List<String> allowedTools) {
    }
}