package com.verbot.auth.dto.request;

/**
 * 申请设备授权码请求体（可空）。
 *
 * <p>用途：{@code POST /api/v1/auth/device/code} 的入参。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.DeviceCodeRequest}。</p>
 */
public class DeviceCodeRequest {

    /** 客户端名称（展示在网页端确认页，可选）。 */
    private String clientName;

    public String getClientName() {
        return clientName;
    }

    public void setClientName(String clientName) {
        this.clientName = clientName;
    }
}