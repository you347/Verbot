package com.verbot.autonomy.inbox.service;

import com.verbot.common.api.ResultCode;

import org.springframework.http.HttpStatus;

/**
 * Autonomy 收件箱领域异常（K-J2）。
 *
 * <p>与 goals/harness 口径一致：不扩充冻结码表，携带
 * {@code (HTTP status, body code, reason_code)}；机器可读原因放在
 * {@code data.reason_code}。</p>
 *
 * <p>reason_code：{@code AUTONOMY_INBOX_LEASE_HELD}、{@code AUTONOMY_INBOX_NOT_CLAIMABLE}、
 * {@code AUTONOMY_INBOX_LEASE_LOST}、{@code AUTONOMY_INBOX_ACK_CONFLICT}、
 * {@code AUTONOMY_INBOX_NOT_DECIDABLE}、{@code AUTONOMY_INBOX_ALREADY_DECIDED}、
 * {@code AUTONOMY_INBOX_PROPOSAL_PENDING}（服务层提案唯一保护）、
 * {@code AUTONOMY_DISABLED}（内部通道开关关闭）。</p>
 */
public class AutonomyInboxException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final HttpStatus status;

    private final int code;

    private final String reasonCode;

    public AutonomyInboxException(HttpStatus status, ResultCode resultCode, String reasonCode,
                                  String message) {
        super(message);
        this.status = status;
        this.code = resultCode.getCode();
        this.reasonCode = reasonCode;
    }

    public HttpStatus getStatus() {
        return status;
    }

    public int getCode() {
        return code;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    /** 404：不存在（内部通道按 id 查询）。 */
    public static AutonomyInboxException notFound() {
        return new AutonomyInboxException(HttpStatus.NOT_FOUND, ResultCode.NOT_FOUND, null,
                "收件箱事件不存在");
    }

    /** 400：参数/枚举/游标非法。 */
    public static AutonomyInboxException badRequest(String message) {
        return new AutonomyInboxException(HttpStatus.BAD_REQUEST, ResultCode.PARAM_INVALID, null,
                message);
    }

    /** 409：租约/状态/决策冲突（reason_code 稳定）。 */
    public static AutonomyInboxException conflict(String reasonCode, String message) {
        return new AutonomyInboxException(HttpStatus.CONFLICT, ResultCode.PARAM_INVALID,
                reasonCode, message);
    }

    /** 503：自主能力开关关闭（内部通道 fail-closed，契约 AUTONOMY_DISABLED）。 */
    public static AutonomyInboxException disabled() {
        return new AutonomyInboxException(HttpStatus.SERVICE_UNAVAILABLE,
                ResultCode.INTERNAL_ERROR, "AUTONOMY_DISABLED",
                "自主能力未启用（verbot.autonomy.enabled=false）");
    }
}