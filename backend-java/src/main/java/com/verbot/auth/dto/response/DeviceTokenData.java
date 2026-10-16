package com.verbot.auth.dto.response;

/**
 * 设备授权轮询响应 data。
 *
 * <p>用途：{@code POST /api/v1/auth/device/token} 成功时 {@code ApiResponse.data} 的结构。
 * {@code status=approved} 时携带 {@code token} 等字段，其余状态仅返回 {@code status}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.DeviceTokenData}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code user_id} / {@code expires_in}）。</p>
 */
public class DeviceTokenData {

    /** 授权状态：pending/approved/denied/expired。 */
    private String status;

    /** JWT Token（status=approved 时存在）。 */
    private String token;

    /** 用户 ID（status=approved 时存在）。 */
    private Long userId;

    /** 账号（status=approved 时存在）。 */
    private String username;

    /** Token 有效期（秒，status=approved 时存在）。 */
    private Integer expiresIn;

    public DeviceTokenData() {
    }

    /** 仅状态（pending/denied/expired 用）。 */
    public static DeviceTokenData of(String status) {
        DeviceTokenData data = new DeviceTokenData();
        data.setStatus(status);
        return data;
    }

    /** 已授权（携带凭据）。 */
    public static DeviceTokenData approved(String token, Long userId, String username, Integer expiresIn) {
        DeviceTokenData data = new DeviceTokenData();
        data.setStatus("approved");
        data.setToken(token);
        data.setUserId(userId);
        data.setUsername(username);
        data.setExpiresIn(expiresIn);
        return data;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getToken() {
        return token;
    }

    public void setToken(String token) {
        this.token = token;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getUsername() {
        return username;
    }

    public void setUsername(String username) {
        this.username = username;
    }

    public Integer getExpiresIn() {
        return expiresIn;
    }

    public void setExpiresIn(Integer expiresIn) {
        this.expiresIn = expiresIn;
    }
}