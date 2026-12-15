package com.verbot.auth.dto.response;

/**
 * 登录会话条目（{@code GET /api/v1/auth/sessions} 的 data.sessions 元素）。
 *
 * <p>会话 ID 为 Token 的 SHA-256 摘要，供单会话踢出接口回传；不暴露 Token 明文。</p>
 */
public class LoginSessionData {

    /** 会话 ID（Token 摘要）。 */
    private String sessionId;

    /** 是否为当前请求所用会话。 */
    private boolean current;

    /** 创建时间（ISO 8601）。 */
    private String createdAt;

    /** 最近活跃时间（ISO 8601）。 */
    private String lastActiveAt;

    /** 会话过期时间（ISO 8601）。 */
    private String expiresAt;

    /** 登录来源 IP。 */
    private String ip;

    /** 登录设备 User-Agent。 */
    private String userAgent;

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public boolean isCurrent() {
        return current;
    }

    public void setCurrent(boolean current) {
        this.current = current;
    }

    public String getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(String createdAt) {
        this.createdAt = createdAt;
    }

    public String getLastActiveAt() {
        return lastActiveAt;
    }

    public void setLastActiveAt(String lastActiveAt) {
        this.lastActiveAt = lastActiveAt;
    }

    public String getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(String expiresAt) {
        this.expiresAt = expiresAt;
    }

    public String getIp() {
        return ip;
    }

    public void setIp(String ip) {
        this.ip = ip;
    }

    public String getUserAgent() {
        return userAgent;
    }

    public void setUserAgent(String userAgent) {
        this.userAgent = userAgent;
    }
}
