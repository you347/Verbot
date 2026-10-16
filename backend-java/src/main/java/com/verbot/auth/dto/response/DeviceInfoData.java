package com.verbot.auth.dto.response;

/**
 * 设备授权码状态响应 data（网页端展示用）。
 *
 * <p>用途：{@code GET /api/v1/auth/device/info} 成功时 {@code ApiResponse.data} 的结构。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.DeviceInfoData}。</p>
 */
public class DeviceInfoData {

    /** 用户码。 */
    private String userCode;

    /** 授权状态：pending/approved/denied/expired。 */
    private String status;

    /** 客户端名称（可选）。 */
    private String clientName;

    /** 剩余有效期（秒）。 */
    private Integer expiresIn;

    public DeviceInfoData() {
    }

    public DeviceInfoData(String userCode, String status, String clientName, Integer expiresIn) {
        this.userCode = userCode;
        this.status = status;
        this.clientName = clientName;
        this.expiresIn = expiresIn;
    }

    public String getUserCode() {
        return userCode;
    }

    public void setUserCode(String userCode) {
        this.userCode = userCode;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getClientName() {
        return clientName;
    }

    public void setClientName(String clientName) {
        this.clientName = clientName;
    }

    public Integer getExpiresIn() {
        return expiresIn;
    }

    public void setExpiresIn(Integer expiresIn) {
        this.expiresIn = expiresIn;
    }
}