package com.verbot.internal.dto;

/**
 * 唤醒回落建任务响应 data，对应 {@code java-api.yaml#WakeExecuteData}。
 */
public class WakeExecuteData {

    private Long taskId;

    private String status;

    public WakeExecuteData() {
    }

    public WakeExecuteData(Long taskId, String status) {
        this.taskId = taskId;
        this.status = status;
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
}