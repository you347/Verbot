package com.verbot.message.dto.response;

import java.time.LocalDateTime;

/**
 * 通信审计消息项，对应 {@code java-api.yaml#AgentMessageItem}（M1-D）。
 *
 * <p>字段对应表 {@code agent_messages}。命名说明：Java 字段 camelCase，对外由
 * Jackson 全局 snake_case 映射输出（{@code senderAgentId} → {@code sender_agent_id} 等）。</p>
 */
public class AgentMessageItem {

    private Long id;

    private Long workspaceId;

    private Long senderAgentId;

    private Long recipientAgentId;

    private String messageType;

    private Long taskId;

    private String requestId;

    private String purpose;

    /** 契约字段 info_scope 为 string，原样回传落库文本。 */
    private String infoScope;

    /** 契约字段 body 为 object，由落库 JSON 文本解析而来。 */
    private Object body;

    private String status;

    /** 契约字段 priority 为 string：落库 TINYINT 0=normal / 1=high。 */
    private String priority;

    private Integer tokenBudget;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
    }

    public Long getSenderAgentId() {
        return senderAgentId;
    }

    public void setSenderAgentId(Long senderAgentId) {
        this.senderAgentId = senderAgentId;
    }

    public Long getRecipientAgentId() {
        return recipientAgentId;
    }

    public void setRecipientAgentId(Long recipientAgentId) {
        this.recipientAgentId = recipientAgentId;
    }

    public String getMessageType() {
        return messageType;
    }

    public void setMessageType(String messageType) {
        this.messageType = messageType;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public String getPurpose() {
        return purpose;
    }

    public void setPurpose(String purpose) {
        this.purpose = purpose;
    }

    public String getInfoScope() {
        return infoScope;
    }

    public void setInfoScope(String infoScope) {
        this.infoScope = infoScope;
    }

    public Object getBody() {
        return body;
    }

    public void setBody(Object body) {
        this.body = body;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getPriority() {
        return priority;
    }

    public void setPriority(String priority) {
        this.priority = priority;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}