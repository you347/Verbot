package com.verbot.autonomy.inbox.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 内部领取请求（{@code InternalAutonomyInboxClaimRequest}）。
 *
 * <p>{@code lease_seconds} 缺省取 {@code verbot.autonomy.inbox.lease-seconds}（默认 60），
 * 显式提供时限定 1..600。</p>
 */
public class InternalAutonomyInboxClaimRequest {

    @NotBlank(message = "claimed_by 不能为空")
    @Size(max = 64, message = "claimed_by 长度不能超过 64 个字符")
    private String claimedBy;

    @Min(value = 1, message = "lease_seconds 必须 ≥ 1")
    @Max(value = 600, message = "lease_seconds 必须 ≤ 600")
    private Integer leaseSeconds;

    public String getClaimedBy() {
        return claimedBy;
    }

    public void setClaimedBy(String claimedBy) {
        this.claimedBy = claimedBy;
    }

    public Integer getLeaseSeconds() {
        return leaseSeconds;
    }

    public void setLeaseSeconds(Integer leaseSeconds) {
        this.leaseSeconds = leaseSeconds;
    }
}