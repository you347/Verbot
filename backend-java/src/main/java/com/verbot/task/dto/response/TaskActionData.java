package com.verbot.task.dto.response;

/**
 * 任务动作响应 data（execute / confirm / input 复用）。
 */
public class TaskActionData {

    private Long taskId;

    private String status;

    private String message;

    public TaskActionData() {
    }

    public TaskActionData(Long taskId, String status, String message) {
        this.taskId = taskId;
        this.status = status;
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

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }
}