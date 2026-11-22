package com.verbot.callback.dto;

/**
 * clarify 卡/答案落库响应体（WB-3b D7）。
 *
 * <p>{@code message_id} 是 canonical 事件 {@code clarify_requested/clarify_resumed}
 * 的唯一引用锚点（事件只存 id/长度/哈希，不复制正文）。{@code duplicate=true} 表示
 * 同一 request_id 的重试，返回首次落库的 message_id。</p>
 */
public class CallbackClarifyMessageResponse {

    private Long messageId;

    private String sessionId;

    /** assistant（card）/ user（answer）。 */
    private String role;

    private boolean duplicate;

    public CallbackClarifyMessageResponse() {
    }

    public CallbackClarifyMessageResponse(Long messageId, String sessionId, String role, boolean duplicate) {
        this.messageId = messageId;
        this.sessionId = sessionId;
        this.role = role;
        this.duplicate = duplicate;
    }

    public Long getMessageId() {
        return messageId;
    }

    public void setMessageId(Long messageId) {
        this.messageId = messageId;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public String getRole() {
        return role;
    }

    public void setRole(String role) {
        this.role = role;
    }

    public boolean isDuplicate() {
        return duplicate;
    }

    public void setDuplicate(boolean duplicate) {
        this.duplicate = duplicate;
    }
}