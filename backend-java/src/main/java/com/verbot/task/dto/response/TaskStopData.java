package com.verbot.task.dto.response;

import java.time.LocalDateTime;

/**
 * 停止任务响应 data，对应 {@code java-api.yaml} stop（文档 7.4）。
 */
public class TaskStopData {

    private Long taskId;

    private String status;

    private LocalDateTime completedAt;

    private String message;

    public TaskStopData() {
    }

    public TaskStopData(Long taskId, String status, LocalDateTime completedAt, String message) {
        this.taskId = taskId;
        this.status = status;
        this.completedAt = completedAt;
        this.message = message;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public LocalDateTime getCompletedAt() {
        return completedAt;
    }

    public void setCompletedAt(LocalDateTime completedAt) {
        this.completedAt = completedAt;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }
}