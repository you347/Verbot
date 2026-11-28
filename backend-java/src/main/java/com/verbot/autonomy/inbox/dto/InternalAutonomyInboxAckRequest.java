package com.verbot.autonomy.inbox.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 内部回写请求（{@code InternalAutonomyInboxAckRequest}）。
 *
 * <p>{@code outcome=done|dropped|failed}（服务层校验枚举以返回 400）；
 * {@code last_error} 只在 failed 时写入（≤512，脱敏摘要）。</p>
 */
public class InternalAutonomyInboxAckRequest {

    @NotBlank(message = "claimed_by 不能为空")
    @Size(max = 64, message = "claimed_by 长度不能超过 64 个字符")
    private String claimedBy;

    @NotBlank(message = "outcome 不能为空")
    private String outcome;

    @Size(max = 512, message = "last_error 长度不能超过 512 个字符")
    private String lastError;

    public String getClaimedBy() {
        return claimedBy;
    }

    public void setClaimedBy(String claimedBy) {
        this.claimedBy = claimedBy;
    }

    public String getOutcome() {
        return outcome;
    }

    public void setOutcome(String outcome) {
        this.outcome = outcome;
    }

    public String getLastError() {
        return lastError;
    }

    public void setLastError(String lastError) {
        this.lastError = lastError;
    }
}