package com.verbot.autonomy.outbox.service;

import com.verbot.common.api.ResultCode;

import org.springframework.http.HttpStatus;

/**
 * Autonomy 投递箱领域异常（K-J2 · AA-10）。
 *
 * <p>与 goals/inbox 口径一致：不扩充冻结码表，携带
 * {@code (HTTP status, body code, reason_code)}；机器可读原因放在
 * {@code data.reason_code}。</p>
 *
 * <p>reason_code：{@code AUTONOMY_OUTBOX_STATE_CONFLICT}（已 sent/dead 或状态冲突）、
 * {@code AUTONOMY_DISABLED}（内部通道开关关闭）。</p>
 */
public class AutonomyOutboxException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final HttpStatus status;

    private final int code;

    private final String reasonCode;

    public AutonomyOutboxException(HttpStatus status, ResultCode resultCode, String reasonCode,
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

    /** 404：消息不存在（内部通道按 id 查询）。 */
    public static AutonomyOutboxException notFound() {
        return new AutonomyOutboxException(HttpStatus.NOT_FOUND, ResultCode.NOT_FOUND, null,
                "投递消息不存在");
    }

    /** 400：参数/枚举/游标/时间非法。 */
    public static AutonomyOutboxException badRequest(String message) {
        return new AutonomyOutboxException(HttpStatus.BAD_REQUEST, ResultCode.PARAM_INVALID, null,
                message);
    }

    /** 409：状态冲突（reason_code 稳定）。 */
    public static AutonomyOutboxException conflict(String reasonCode, String message) {
        return new AutonomyOutboxException(HttpStatus.CONFLICT, ResultCode.PARAM_INVALID,
                reasonCode, message);
    }

    /** 503：自主能力开关关闭（内部通道 fail-closed，契约 AUTONOMY_DISABLED）。 */
    public static AutonomyOutboxException disabled() {
        return new AutonomyOutboxException(HttpStatus.SERVICE_UNAVAILABLE,
                ResultCode.INTERNAL_ERROR, "AUTONOMY_DISABLED",
                "自主能力未启用（verbot.autonomy.enabled=false）");
    }
}