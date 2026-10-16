package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 本地客户端轮询领取 Token 请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/device/token} 的入参。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.DeviceTokenRequest}。</p>
 */
public class DeviceTokenRequest {

    /** 申请设备码时返回的 device_code。 */
    @NotBlank(message = "不能为空")
    private String deviceCode;

    public String getDeviceCode() {
        return deviceCode;
    }

    public void setDeviceCode(String deviceCode) {
        this.deviceCode = deviceCode;
    }
}