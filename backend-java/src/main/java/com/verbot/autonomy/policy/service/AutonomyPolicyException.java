package com.verbot.autonomy.policy.service;

import com.verbot.common.api.ResultCode;

import org.springframework.http.HttpStatus;

/**
 * Autonomy 策略领域异常（K-J2）。
 *
 * <p>与 goals 一致：不扩充冻结码表；携带 {@code (HTTP status, body code, reason_code)}，
 * reason_code 目前只有 {@code AUTONOMY_VERSION_CONFLICT}（PUT 乐观锁）。</p>
 */
public class AutonomyPolicyException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final HttpStatus status;

    private final int code;

    private final String reasonCode;

    public AutonomyPolicyException(HttpStatus status, ResultCode resultCode, String reasonCode,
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

    /** 400：参数/枚举/策略 JSON 非法。 */
    public static AutonomyPolicyException badRequest(String message) {
        return new AutonomyPolicyException(HttpStatus.BAD_REQUEST, ResultCode.PARAM_INVALID, null,
                message);
    }

    /** 409：版本冲突。 */
    public static AutonomyPolicyException versionConflict() {
        return new AutonomyPolicyException(HttpStatus.CONFLICT, ResultCode.PARAM_INVALID,
                "AUTONOMY_VERSION_CONFLICT", "策略版本已变化，请刷新后重试");
    }
}