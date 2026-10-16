package com.verbot.auth.dto.response;

/**
 * 设备授权码响应 data。
 *
 * <p>用途：{@code POST /api/v1/auth/device/code} 成功时 {@code ApiResponse.data} 的结构。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.DeviceCodeData}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case
 * （{@code device_code} / {@code user_code} / {@code verification_uri} /
 * {@code verification_uri_complete} / {@code expires_in}）。</p>
 */
public class DeviceCodeData {

    /** 设备码（长随机串，客户端轮询用，保密，不展示给用户）。 */
    private String deviceCode;

    /** 用户码（人读短码，形如 ABCD-EFGH）。 */
    private String userCode;

    /** 网页端授权地址。 */
    private String verificationUri;

    /** 携带 user_code 的完整授权地址（可直接打开）。 */
    private String verificationUriComplete;

    /** 设备码有效期（秒）。 */
    private Integer expiresIn;

    /** 客户端轮询间隔（秒）。 */
    private Integer interval;

    public DeviceCodeData() {
    }

    public DeviceCodeData(String deviceCode, String userCode, String verificationUri,
                          String verificationUriComplete, Integer expiresIn, Integer interval) {
        this.deviceCode = deviceCode;
        this.userCode = userCode;
        this.verificationUri = verificationUri;
        this.verificationUriComplete = verificationUriComplete;
        this.expiresIn = expiresIn;
        this.interval = interval;
    }

    public String getDeviceCode() {
        return deviceCode;
    }

    public void setDeviceCode(String deviceCode) {
        this.deviceCode = deviceCode;
    }

    public String getUserCode() {
        return userCode;
    }

    public void setUserCode(String userCode) {
        this.userCode = userCode;
    }

    public String getVerificationUri() {
        return verificationUri;
    }

    public void setVerificationUri(String verificationUri) {
        this.verificationUri = verificationUri;
    }

    public String getVerificationUriComplete() {
        return verificationUriComplete;
    }

    public void setVerificationUriComplete(String verificationUriComplete) {
        this.verificationUriComplete = verificationUriComplete;
    }

    public Integer getExpiresIn() {
        return expiresIn;
    }

    public void setExpiresIn(Integer expiresIn) {
        this.expiresIn = expiresIn;
    }

    public Integer getInterval() {
        return interval;
    }

    public void setInterval(Integer interval) {
        this.interval = interval;
    }
}