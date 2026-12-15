package com.verbot.auth.enums;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

/**
 * 验证码用途（scene）。
 *
 * <p>用途：对应 {@code verification_codes.scene} 列与 send-code 请求体的 {@code type} 字段。</p>
 *
 * <p>依据契约：{@code doc/架构决策记录.md §十五 第 8 条}（取值已冻结）、
 * {@code database/schema.sql} verification_codes.scene 列注释、
 * {@code contracts/openapi/java-api.yaml} → {@code SendCodeRequest.type}。</p>
 *
 * <p>命名说明：枚举常量 UPPER_SNAKE_CASE，持久化值为 snake_case 小写字符串（{@link #getValue()}）。</p>
 */
public enum VerificationScene {

    /** 注册。 */
    REGISTER("register"),

    /** 登录。 */
    LOGIN("login"),

    /** 重置密码。 */
    RESET_PASSWORD("reset_password"),

    /** 绑定邮箱。 */
    BIND_EMAIL("bind_email"),

    /** 绑定手机号。 */
    BIND_PHONE("bind_phone"),

    /** 解绑手机号。 */
    UNBIND_PHONE("unbind_phone"),

    /** 解绑邮箱。 */
    UNBIND_EMAIL("unbind_email");

    private final String value;

    VerificationScene(String value) {
        this.value = value;
    }

    /** 持久化与对外传输使用的 snake_case 值。 */
    public String getValue() {
        return value;
    }

    /**
     * 由请求体字符串解析用途。
     *
     * @param value register/login/reset_password/bind_email/bind_phone/unbind_phone/unbind_email
     * @return 对应枚举
     * @throws BusinessException 取值不在冻结集合内（40001 参数校验失败）
     */
    public static VerificationScene fromValue(String value) {
        if (value != null) {
            for (VerificationScene scene : values()) {
                if (scene.value.equals(value)) {
                    return scene;
                }
            }
        }
        throw new BusinessException(ResultCode.PARAM_INVALID, "不支持的验证码用途(type): " + value);
    }
}