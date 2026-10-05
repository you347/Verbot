package com.verbot.auth.dto.response;

/**
 * 登录成功响应 data（三种登录方式统一）。
 *
 * <p>用途：{@code POST /api/v1/auth/login} 成功时 {@code ApiResponse.data} 的结构。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.LoginData}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code user_id} / {@code has_email} / {@code expires_in}）。</p>
 */
public class LoginData {

    /** 用户 ID。 */
    private Long userId;

    /** 账号（昵称）。 */
    private String username;

    /** 手机号。 */
    private String phone;

    /** 邮箱（未绑定时为 null）。 */
    private String email;

    /** 是否已绑定邮箱。 */
    private Boolean hasEmail;

    /** JWT Token。 */
    private String token;

    /** Token 有效期（秒），示例 7200。 */
    private Integer expiresIn;

    public LoginData() {
    }

    public LoginData(Long userId, String username, String phone, String email,
                     Boolean hasEmail, String token, Integer expiresIn) {
        this.userId = userId;
        this.username = username;
        this.phone = phone;
        this.email = email;
        this.hasEmail = hasEmail;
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

    public String getEmail() {
        return email;
    }

    public void setEmail(String email) {
        this.email = email;
    }

    public Boolean getHasEmail() {
        return hasEmail;
    }

    public void setHasEmail(Boolean hasEmail) {
        this.hasEmail = hasEmail;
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