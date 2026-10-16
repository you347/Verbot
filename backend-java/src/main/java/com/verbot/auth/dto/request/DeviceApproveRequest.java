package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 网页端确认设备授权请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/device/approve} 的入参。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.DeviceApproveRequest}。</p>
 */
public class DeviceApproveRequest {

    /** 用户码（网页端展示的短码）。 */
    @NotBlank(message = "不能为空")
    private String userCode;

    public String getUserCode() {
        return userCode;
    }

    public void setUserCode(String userCode) {
        this.userCode = userCode;
    }
}