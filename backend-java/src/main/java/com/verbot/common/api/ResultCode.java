package com.verbot.common.api;

/**
 * 业务错误码（已冻结，不得增删语义）。
 *
 * <p>用途：统一响应体 {@link ApiResponse#getCode()} 的取值来源。</p>
 *
 * <p>依据契约：{@code doc/电子规划/p1/P1落地设计.md §9.1 冻结码表}（权威）。</p>
 *
 * <p>命名说明：枚举常量名用 UPPER_SNAKE_CASE，取值为契约冻结的整型错误码。</p>
 */
public enum ResultCode {

    /** 成功。 */
    SUCCESS(200, "成功"),

    /** 参数校验失败。 */
    PARAM_INVALID(40001, "参数校验失败"),

    /** 验证码错误或过期。 */
    CODE_INVALID(40002, "验证码错误或过期"),

    /** 手机号或邮箱格式错误。 */
    PHONE_FORMAT_ERROR(40003, "手机号或邮箱格式错误"),

    /** 未登录或 Token 失效。 */
    UNAUTHORIZED(40101, "未登录或 Token 失效"),

    /** 无权限访问。 */
    FORBIDDEN(40301, "无权限访问"),

    /** 资源不存在。 */
    NOT_FOUND(40401, "资源不存在"),

    /**
     * Agent 不存在。
     *
     * <p>注：契约文件 {@code contracts/openapi/java-api.yaml} 将该码描述为「用户不存在」，
     * 与本文档（「Agent 不存在」）存在表述冲突；该冲突的记录与处置见
     * {@code doc/电子规划/p1/P1落地设计.md §9.3}。
     * 本次以「Agent 不存在」为准，联调前需与契约维护人（B）确认后统一。</p>
     */
    AGENT_NOT_FOUND(40402, "Agent 不存在"),

    /** 账号已存在（用户名已被占用）。 */
    ACCOUNT_EXISTS(40901, "账号已存在"),

    /** 手机号已注册。 */
    PHONE_REGISTERED(40902, "手机号已注册"),

    /** 邮箱已被绑定。 */
    EMAIL_BOUND(40903, "邮箱已被绑定"),

    /** 请求过于频繁（含验证码发送过频）。 */
    TOO_MANY_REQUESTS(42901, "请求过于频繁"),

    /** 服务器内部错误。 */
    INTERNAL_ERROR(50001, "服务器内部错误");

    private final int code;
    private final String message;

    ResultCode(int code, String message) {
        this.code = code;
        this.message = message;
    }

    public int getCode() {
        return code;
    }

    public String getMessage() {
        return message;
    }
}