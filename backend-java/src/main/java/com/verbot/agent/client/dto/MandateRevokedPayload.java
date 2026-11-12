package com.verbot.agent.client.dto;

/**
 * Mandate 撤销通知请求体，对应
 * {@code python-internal.yaml#/api/v1/tasks/{task_id}/mandate/revoked}。
 *
 * <p>仅携带撤销原因（可空）；Python 收到后置撤销标记并在安全点收尾，
 * 不做硬停（T0-3b）。</p>
 */
public class MandateRevokedPayload {

    /** 撤销原因（可空）。 */
    private String reason;

    public MandateRevokedPayload() {
    }

    public MandateRevokedPayload(String reason) {
        this.reason = reason;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }
}
