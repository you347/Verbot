package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;

import java.util.Map;

/**
 * 回调通信审计消息请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/messages}，通信中心产生/转发一条 Agent 间消息时
 * 由 Python 回调，Java 写入 {@code agent_messages} 表（M1-D）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackMessageRequest}（M1 新增）。仅 {@code message_type} 必填。</p>
 *
 * <p>类型口径（E-1 已闭合，2026-10-15）：契约原先将 {@code info_scope} / {@code priority}
 * 定义为 <b>string</b>，与 {@code agent_messages} 表的 JSON / TINYINT 不符；经用户授权
 * 豁免 D52「只增不改」后，<b>契约已对齐表结构</b>——{@code info_scope} 为 object、
 * {@code priority} 为 integer。故本 DTO 与 Python 侧均<b>不再做兼容转换</b>，
 * 仅在落库时把 {@code info_scope} 序列化为 JSON 文本写入列。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case。</p>
 */
public class CallbackMessageRequest {

    /** 消息类型（必填）。 */
    @NotBlank(message = "不能为空")
    private String messageType;

    /** 幂等键（可选），Java 侧按它去重（重复投递同一 request_id 只落库一次）。 */
    private String requestId;

    /** 工作区 ID。 */
    private Long workspaceId;

    /** 发送方 Agent ID（agent_messages 列为 NOT NULL）。 */
    private Long senderAgentId;

    /** 接收方 Agent ID（未定/广播可空）。 */
    private Long recipientAgentId;

    /** 关联任务 ID。 */
    private Long taskId;

    /** 去重键（SHA-256，CHAR(64)）。 */
    private String dedupKey;

    /** 通信目的（无明确目的不得进入通信流程）。 */
    private String purpose;

    /** 所需信息范围（契约已改为 object；落库序列化为 JSON 文本）。 */
    private Map<String, Object> infoScope;

    /** 消息正文/结构化数据（JSON）。 */
    private Map<String, Object> body;

    /** 通信状态。 */
    private String status;

    /** 优先级（契约已改为 integer，0=普通 1=高，对齐 agent_messages.priority TINYINT）。 */
    private Integer priority;

    /** 单次响应最大 Token 预算。 */
    private Integer tokenBudget;

    public String getMessageType() {
        return messageType;
    }

    public void setMessageType(String messageType) {
        this.messageType = messageType;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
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

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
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
}