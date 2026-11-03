package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.util.Map;

/**
 * 回调对话日志请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/conversations}，Python 每产生一条对话消息时回调，
 * 由 Java 写入 {@code conversation_logs} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackConversationRequest}（文档 8.2 / 第十五节表 24）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code user_id} / {@code agent_id} 等）。</p>
 */
public class CallbackConversationRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 侧按它去重——
     * 重复投递同一 request_id 只落库一次（P2/T22，见 doc/电子规划/p2/P2落地设计.md §4.2）。 */
    private String requestId;

    /** 用户 ID（Python 信任 Java 传入值，不重复做身份认证）。 */
    @NotNull(message = "不能为空")
    private Long userId;

    /** Agent ID。 */
    @NotNull(message = "不能为空")
    private Long agentId;

    /** 关联任务 ID（纯聊天类型可为空）。 */
    private Long taskId;

    /** 会话标识（P4.5 §5.1）：可空，缺省由 Java 按 {@code task_id} 反查回填。 */
    private String sessionId;

    /** 角色：user/assistant/system/tool。 */
    @NotBlank(message = "不能为空")
    private String role;

    /** 消息内容。 */
    @NotBlank(message = "不能为空")
    private String content;

    /** Token 数量（用于统计）。 */
    private Integer tokenCount;

    /** 附加信息：{tool_name, tool_input, tool_output, latency_ms}。 */
    private Map<String, Object> metadata;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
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

    public Integer getTokenCount() {
        return tokenCount;
    }

    public void setTokenCount(Integer tokenCount) {
        this.tokenCount = tokenCount;
    }

    public Map<String, Object> getMetadata() {
        return metadata;
    }

    public void setMetadata(Map<String, Object> metadata) {
        this.metadata = metadata;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }
}