package com.verbot.conversation.dto.response;

import java.time.LocalDateTime;

/**
 * 对话消息，对应 {@code contracts/openapi/java-api.yaml#ConversationMessage}（文档 8.1）。
 *
 * <p>对外字段经 Jackson snake_case 映射为
 * {@code id / task_id / session_id / role / content / created_at / metadata}。</p>
 */
public class ConversationMessage {

    private Long id;

    private Long taskId;

    private String sessionId;

    /** 角色：user/assistant/system/tool。 */
    private String role;

    private String content;

    private LocalDateTime createdAt;

    private ConversationMetadata metadata;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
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

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public ConversationMetadata getMetadata() {
        return metadata;
    }

    public void setMetadata(ConversationMetadata metadata) {
        this.metadata = metadata;
    }
}
