package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/**
 * 回调发送通知请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/notifications}，Agent 报错 / 任务完成 / 需要输入时回调，
 * 由 Java 写入 {@code notifications} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackNotificationRequest}（文档 10.5 / 第十五节表 24）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code agent_id} / {@code task_id}）。</p>
 */
public class CallbackNotificationRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 侧按它去重——
     * 重复投递同一 request_id 只落库一次（P2/T22，见 doc/电子规划/p2/P2落地设计.md §4.2）。 */
    private String requestId;

    /** 接收用户 ID。 */
    @NotNull(message = "不能为空")
    private Long userId;

    /** 类型：agent_error/task_done/waiting_input。 */
    @NotBlank(message = "不能为空")
    private String type;

    /** 通知标题。 */
    @NotBlank(message = "不能为空")
    private String title;

    /** 通知内容。 */
    @NotBlank(message = "不能为空")
    private String content;

    /** 关联 Agent ID（可选）。 */
    private Long agentId;

    /** 关联任务 ID（可选）。 */
    private Long taskId;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getType() {
        return type;
    }

    public void setType(String type) {
        this.type = type;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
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

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }
}