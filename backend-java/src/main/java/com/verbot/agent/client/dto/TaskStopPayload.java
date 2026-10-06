package com.verbot.agent.client.dto;

/**
 * 停止任务请求体，对应 {@code python-internal.yaml#TaskStopRequest}。
 */
public class TaskStopPayload {

    private Long userId;

    public TaskStopPayload() {
    }

    public TaskStopPayload(Long userId) {
        this.userId = userId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }
}