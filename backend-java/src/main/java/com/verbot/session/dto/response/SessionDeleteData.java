package com.verbot.session.dto.response;

/**
 * 删除会话响应 data，对应 {@code contracts/openapi/java-api.yaml#SessionDeleteData}（P4.5）。
 *
 * <p>软删 Session 与其全部顶层 Task，{@code conversation_logs / outputs / memories} 保留审计。
 * 重复删除幂等，返回 {@code deleted=true}。</p>
 */
public class SessionDeleteData {

    private String sessionId;

    private boolean deleted;

    public SessionDeleteData() {
    }

    public SessionDeleteData(String sessionId, boolean deleted) {
        this.sessionId = sessionId;
        this.deleted = deleted;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public boolean isDeleted() {
        return deleted;
    }

    public void setDeleted(boolean deleted) {
        this.deleted = deleted;
    }
}