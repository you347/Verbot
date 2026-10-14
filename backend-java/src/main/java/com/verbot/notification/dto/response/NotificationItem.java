package com.verbot.notification.dto.response;

import java.time.LocalDateTime;

/**
 * 通知列表项，对应 {@code contracts/openapi/java-api.yaml} 第十节 notification 列表项。
 *
 * <p>字段与 {@code database/schema.sql} 的 {@code notifications} 表一致（列名以 schema 为准）：
 * 对外 JSON 为 {@code id / type / title / content / agent_id / task_id / is_read / read_at / created_at}。</p>
 *
 * <p>注意：WebSocket 通知事件（{@code contracts/ws/events.md 5.4}）是<b>另一套字段</b>
 * （{@code notification_type / agent_name / priority}），前端在 store 层做归一化，两套不可相互"对齐"。</p>
 */
public class NotificationItem {

    private Long id;

    /** 通知类型：agent_error/task_done/system_update/waiting_input。 */
    private String type;

    private String title;

    private String content;

    private Long agentId;

    private Long taskId;

    private Boolean isRead;

    private LocalDateTime readAt;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public Boolean getIsRead() {
        return isRead;
    }

    public void setIsRead(Boolean isRead) {
        this.isRead = isRead;
    }

    public LocalDateTime getReadAt() {
        return readAt;
    }

    public void setReadAt(LocalDateTime readAt) {
        this.readAt = readAt;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
