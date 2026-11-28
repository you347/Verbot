package com.verbot.autonomy.goal.service;

import com.verbot.common.api.ResultCode;

import org.springframework.http.HttpStatus;

/**
 * Autonomy 目标领域异常（K-J1）。
 *
 * <p>背景：契约要求 409/404 等语义，但冻结码表（{@link ResultCode}）没有
 * 「目标状态冲突/版本冲突/上限」的业务码。与 Harness Job 一致，不扩充冻结码表：
 * 携带 {@code (HTTP status, body code, reason_code)}，由
 * {@code AutonomyExceptionHandler} 输出为
 * {@code HTTP 409 + body code 40001 + data.reason_code=AUTONOMY_*}。</p>
 *
 * <p>reason_code 取值（契约 PATCH/POST 描述）：{@code AUTONOMY_GOAL_LIMIT_EXCEEDED}、
 * {@code AUTONOMY_VERSION_CONFLICT}、{@code AUTONOMY_GOAL_STATE_CONFLICT}。</p>
 */
public class AutonomyGoalException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final HttpStatus status;

    private final int code;

    private final String reasonCode;

    public AutonomyGoalException(HttpStatus status, ResultCode resultCode, String reasonCode,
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

    /** 404：不存在 / 越权（统一，不枚举）。 */
    public static AutonomyGoalException notFound() {
        return new AutonomyGoalException(HttpStatus.NOT_FOUND, ResultCode.NOT_FOUND, null,
                "目标不存在");
    }

    /** 400：参数/枚举/游标非法。 */
    public static AutonomyGoalException badRequest(String message) {
        return new AutonomyGoalException(HttpStatus.BAD_REQUEST, ResultCode.PARAM_INVALID, null,
                message);
    }

    /** 409：状态机/版本/上限冲突（reason_code 契约稳定）。 */
    public static AutonomyGoalException conflict(String reasonCode, String message) {
        return new AutonomyGoalException(HttpStatus.CONFLICT, ResultCode.PARAM_INVALID, reasonCode,
                message);
    }
}