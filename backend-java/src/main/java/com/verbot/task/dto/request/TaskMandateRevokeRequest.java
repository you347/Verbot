package com.verbot.task.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 撤销任务授权请求体，对应 {@code java-api.yaml#/api/v1/tasks/{task_id}/mandate/revoke}。
 *
 * <p>{@code reason} 可选；长度上限与 {@code task_mandates.revoke_reason VARCHAR(200)} 对齐。</p>
 */
public class TaskMandateRevokeRequest {

    @Size(max = 200, message = "撤销原因不能超过 200 字")
    private String reason;

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }
}
