package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 通信审计消息实体，映射表 {@code agent_messages}（M1-D）。
 *
 * <p>用途：由 Python 回调（{@code POST /api/v1/callback/messages}）写入；
 * 读侧为 {@code GET /api/v1/messages}（工作台展示）。</p>
 *
 * <p>依据契约：{@code database/schema.sql} §8.3 {@code agent_messages} 表。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名；
 * {@code info_scope} / {@code body} 为 JSON 列，实体以 JSON 字符串承接
 * （与 {@code conversation_logs.metadata} 一致）。</p>
 */
@TableName("agent_messages")
public class AgentMessage {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long workspaceId;

    private Long senderAgentId;

    private Long recipientAgentId;

    private String messageType;

    private Long taskId;

    private String requestId;

    private String dedupKey;

    private String purpose;

    /** JSON 列，实体以 JSON 字符串承接。 */
    private String infoScope;

    /** JSON 列，实体以 JSON 字符串承接。 */
    private String body;

    private String status;

    /** TINYINT：0=普通 1=高。 */
    private Integer priority;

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

    public String getDedupKey() {
        return dedupKey;
    }

    public void setDedupKey(String dedupKey) {
        this.dedupKey = dedupKey;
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

    public String getBody() {
        return body;
    }

    public void setBody(String body) {
        this.body = body;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getPriority() {
        return priority;
    }

    public void setPriority(Integer priority) {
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