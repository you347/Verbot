package com.verbot.agent.client.dto;

/**
 * 操作许可回执，对应 Python 内部接口 {@code POST /api/v1/tasks/{task_id}/permission}。
 *
 * <p>只传决定，不传命令原文：命令原文由 Python 在发起请求时已快照到 WS 事件里，
 * 两边各存一份容易对不上。</p>
 */
public class TaskPermissionPayload {

    private String requestId;

    /** allow_once / allow_task / deny */
    private String decision;

    public TaskPermissionPayload() {
    }

    public TaskPermissionPayload(String requestId, String decision) {
        this.requestId = requestId;
        this.decision = decision;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public String getDecision() {
        return decision;
    }

    public void setDecision(String decision) {
        this.decision = decision;
    }
}
