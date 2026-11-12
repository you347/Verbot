package com.verbot.task.dto.response;

import java.time.LocalDateTime;

/**
 * 创建任务响应 data，对应 {@code java-api.yaml#TaskCreateData}（文档 7.1）。
 */
public class TaskCreateData {

    private Long taskId;

    /** 本次任务所属会话；同一聊天区的下一次提交要把它带回来。 */
    private String sessionId;

    private String status;

    private LocalDateTime createdAt;

    /** 关联授权 ID（P5/V3，只读）。 */
    private Long mandateId;

    /** 阶段投影（P5/V6，只读、不落库；创建时为 working/queued）。 */
    private String stage;

    public TaskCreateData() {
    }

    public TaskCreateData(Long taskId, String status, LocalDateTime createdAt) {
        this.taskId = taskId;
        this.status = status;
        this.createdAt = createdAt;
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

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public Long getMandateId() {
        return mandateId;
    }

    public void setMandateId(Long mandateId) {
        this.mandateId = mandateId;
    }

    public String getStage() {
        return stage;
    }

    public void setStage(String stage) {
        this.stage = stage;
    }
}