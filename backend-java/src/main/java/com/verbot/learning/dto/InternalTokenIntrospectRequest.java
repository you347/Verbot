package com.verbot.learning.dto;

/**
 * Python -> Java 登录态回查请求（内部通道）。
 */
public class InternalTokenIntrospectRequest {

    private Long userId;
    private String token;

    public Long getUserId() { return userId; }
    public void setUserId(Long userId) { this.userId = userId; }
    public String getToken() { return token; }
    public void setToken(String token) { this.token = token; }
}
