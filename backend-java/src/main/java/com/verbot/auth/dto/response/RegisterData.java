package com.verbot.auth.dto.response;

/**
 * 注册成功响应 data。
 *
 * <p>用途：{@code POST /api/v1/auth/register} 成功时 {@code ApiResponse.data} 的结构。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.RegisterData}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code user_id} / {@code expires_in}）。</p>
 */
public class RegisterData {

    /** 用户 ID。 */
    private Long userId;

    /** 账号（昵称）。 */
    private String username;

    /** 手机号。 */
    private String phone;

    /** JWT Token。 */
    private String token;

    /** Token 有效期（秒），示例 7200。 */
    private Integer expiresIn;

    public RegisterData() {
    }

    public RegisterData(Long userId, String username, String phone, String token, Integer expiresIn) {
        this.userId = userId;
        this.username = username;
        this.phone = phone;
        this.token = token;
        this.expiresIn = expiresIn;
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

    public String getPhone() {
        return phone;
    }

    public void setPhone(String phone) {
        this.phone = phone;
    }

    public String getToken() {
        return token;
    }

    public void setToken(String token) {
        this.token = token;
    }

    public Integer getExpiresIn() {
        return expiresIn;
    }

    public void setExpiresIn(Integer expiresIn) {
        this.expiresIn = expiresIn;
    }
}