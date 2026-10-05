package com.verbot.auth.dto.response;

/**
 * 刷新 Token 响应 data。
 *
 * <p>用途：{@code POST /api/v1/auth/refresh} 成功时 {@code ApiResponse.data} 的结构。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.TokenData}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code expires_in}）。</p>
 */
public class TokenData {

    /** 新的 JWT Token。 */
    private String token;

    /** Token 有效期（秒），示例 7200。 */
    private Integer expiresIn;

    public TokenData() {
    }

    public TokenData(String token, Integer expiresIn) {
        this.token = token;
        this.expiresIn = expiresIn;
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