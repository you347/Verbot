package com.verbot.common.exception;

import com.verbot.common.api.ResultCode;

/**
 * 业务异常。
 *
 * <p>用途：Service 层抛出可预期的业务错误（如验证码错误、手机号已注册），
 * 由 {@link GlobalExceptionHandler} 统一转换为 {@code ApiResponse}，不向客户端回显堆栈。</p>
 *
 * <p>依据契约：{@code doc/电子规划/p1/P1落地设计.md §九（错误码）}、
 * {@code doc/架构决策记录.md §五（common 模块：统一响应体、全局异常）}。</p>
 *
 * <p>安全说明：message 面向客户端，禁止携带 Token / 密码 / API Key / SQL 等敏感信息。</p>
 */
public class BusinessException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    /** 冻结的业务错误码。 */
    private final int code;

    public BusinessException(ResultCode resultCode) {
        super(resultCode.getMessage());
        this.code = resultCode.getCode();
    }

    /** 使用自定义文案，但仍沿用冻结的错误码。 */
    public BusinessException(ResultCode resultCode, String message) {
        super(message);
        this.code = resultCode.getCode();
    }

    public int getCode() {
        return code;
    }
}