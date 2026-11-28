package com.verbot.autonomy.inbox.dto;

import jakarta.validation.constraints.Size;

/**
 * 提案决策请求（{@code AutonomyInboxDecisionRequest}）。
 *
 * <p>{@code decision} 必填（approve/reject/defer，服务层校验枚举以返回 400 而非框架
 * 反序列化 500）；{@code reason} 可选（≤512，用户可见；不写入事件 payload）。</p>
 */
public class AutonomyInboxDecisionRequest {

    private String decision;

    @Size(max = 512, message = "reason 长度不能超过 512 个字符")
    private String reason;

    public String getDecision() {
        return decision;
    }

    public void setDecision(String decision) {
        this.decision = decision;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }
}