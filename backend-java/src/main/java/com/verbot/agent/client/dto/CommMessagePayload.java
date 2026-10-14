package com.verbot.agent.client.dto;

import java.util.List;
import java.util.Map;

/**
 * 通信中心请求体，对应 {@code python-internal.yaml#CommMessageRequest}（M1-D）。
 *
 * <p>触发 {@code POST /api/v1/comm/messages} 的 8 步流程：
 * 工作区隔离 → 权限 → 共享记忆命中 → 去重/复用 → 规则放行｜转管理者 → 转发 →
 * Schema 校验 → 通信日志 → 按需回写共享记忆。字段与 {@code agent_messages} 表对齐；
 * {@code info_scope} / {@code priority} 以表结构为准（JSON / TINYINT）。</p>
 */
public class CommMessagePayload {

    private Long workspaceId;

    private Long senderAgentId;

    private Long recipientAgentId;

    private String messageType;

    private Long taskId;

    private String requestId;

    private String purpose;

    private Map<String, Object> infoScope;

    private Map<String, Object> body;

    private Integer priority;

    private Integer tokenBudget;

    private List<Long> chain;

    private Boolean writeBack;

    private Long userId;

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

    public Map<String, Object> getInfoScope() {
        return infoScope;
    }

    public void setInfoScope(Map<String, Object> infoScope) {
        this.infoScope = infoScope;
    }

    public Map<String, Object> getBody() {
        return body;
    }

    public void setBody(Map<String, Object> body) {
        this.body = body;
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

    public List<Long> getChain() {
        return chain;
    }

    public void setChain(List<Long> chain) {
        this.chain = chain;
    }

    public Boolean getWriteBack() {
        return writeBack;
    }

    public void setWriteBack(Boolean writeBack) {
        this.writeBack = writeBack;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }
}