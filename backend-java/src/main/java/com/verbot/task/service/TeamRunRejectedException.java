package com.verbot.task.service;

/**
 * 团队执行拒绝（WB-15）：{@code reason_code} 前缀 + HTTP 状态，不新增错误码语义。
 *
 * <p>常见码：{@code team_disabled} / {@code team_plan_missing} /
 * {@code team_members_mismatch} / {@code team_isolation_unsupported} /
 * {@code parent_state_invalid} / {@code run_not_found} / {@code run_ended}。</p>
 */
public class TeamRunRejectedException extends RuntimeException {

    private final String reasonCode;

    private final int httpStatus;

    public TeamRunRejectedException(String reasonCode, String message) {
        this(reasonCode, message, 400);
    }

    public TeamRunRejectedException(String reasonCode, String message, int httpStatus) {
        super(message);
        this.reasonCode = reasonCode;
        this.httpStatus = httpStatus;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public int getHttpStatus() {
        return httpStatus;
    }
}