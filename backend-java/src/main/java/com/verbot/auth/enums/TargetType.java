package com.verbot.auth.enums;

import java.util.regex.Pattern;

/**
 * 验证码接收方类型（target_type）。
 *
 * <p>用途：对应 {@code verification_codes.target_type} 列，标识 target 是手机号还是邮箱。</p>
 *
 * <p>依据契约：{@code database/schema.sql} verification_codes.target_type 列注释
 * （phone/email）、{@code doc/架构决策记录.md §十五 第 8 条}。</p>
 */
public enum TargetType {

    /** 手机号（默认中国大陆 11 位）。 */
    PHONE("phone"),

    /** 邮箱。 */
    EMAIL("email");

    /** 中国大陆手机号：1 开头 + 3-9 + 9 位数字。 */
    private static final Pattern CN_MOBILE = Pattern.compile("^1[3-9]\\d{9}$");

    /** 基础邮箱格式（宽松校验，最终以发送渠道回执为准）。 */
    private static final Pattern EMAIL_PATTERN = Pattern.compile("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$");

    private final String value;

    TargetType(String value) {
        this.value = value;
    }

    public String getValue() {
        return value;
    }

    /** 是否为合法的大陆手机号。 */
    public static boolean isPhone(String target) {
        return target != null && CN_MOBILE.matcher(target).matches();
    }

    /** 是否为合法的邮箱格式。 */
    public static boolean isEmail(String target) {
        return target != null && EMAIL_PATTERN.matcher(target).matches();
    }

    /**
     * 依据 target 内容推断接收方类型。
     *
     * @param target 手机号或邮箱
     * @return PHONE 或 EMAIL
     * @throws IllegalArgumentException 两者都不匹配时抛出，由调用方转为业务错误
     */
    public static TargetType detect(String target) {
        if (isPhone(target)) {
            return PHONE;
        }
        if (isEmail(target)) {
            return EMAIL;
        }
        throw new IllegalArgumentException("无法识别的接收方（既不是手机号也不是邮箱）");
    }
}