package com.verbot.task.dto.response;

/**
 * 重试任务响应 data，对应 {@code java-api.yaml} retry（文档 7.5）。
 */
public class TaskRetryData {

    private Long taskId;

    private String status;

    private Integer retryCount;

    private String message;

    public TaskRetryData() {
    }

    public TaskRetryData(Long taskId, String status, Integer retryCount, String message) {
        this.taskId = taskId;
        this.status = status;
        this.retryCount = retryCount;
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

    public Integer getRetryCount() {
        return retryCount;
    }

    public void setRetryCount(Integer retryCount) {
        this.retryCount = retryCount;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }
}