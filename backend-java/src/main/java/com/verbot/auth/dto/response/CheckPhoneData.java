package com.verbot.auth.dto.response;

/**
 * 检查手机号是否已注册响应 data。
 *
 * <p>用途：{@code GET /api/v1/auth/check-phone?phone=} 成功时 {@code ApiResponse.data} 的结构。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.CheckPhoneData}。</p>
 */
public class CheckPhoneData {

    /** 该手机号是否已被注册。 */
    private Boolean registered;

    public CheckPhoneData() {
    }

    public CheckPhoneData(Boolean registered) {
        this.registered = registered;
    }

    public Boolean getRegistered() {
        return registered;
    }

    public void setRegistered(Boolean registered) {
        this.registered = registered;
    }
}