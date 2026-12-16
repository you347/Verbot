package com.verbot.common.security;

import java.util.Locale;
import java.util.Set;

/**
 * 密码强度策略（P1 / M-05：密码策略提升到 8+ 并拦截常见弱口令）。
 *
 * <p>为什么放在公共安全包：注册、改密、找回密码三个入口必须用同一套判据，
 * 分散在 DTO 注解里只能校验长度，弱口令表无法表达。</p>
 *
 * <p>边界：只做「长度 + 弱口令 + 重复字符」三项确定性检查，不引入外部字典文件；
 * 口令比对仍由 BCrypt 负责，本类不接触任何用户数据。返回 {@code null} 表示通过，
 * 否则返回可直接展示给用户的中文原因。</p>
 */
public final class PasswordPolicy {

    /** 最短长度（与安全审查 M-05 的建议一致）。 */
    public static final int MIN_LENGTH = 8;
    /** 最长长度：BCrypt 只处理前 72 字节，64 留出余量。 */
    public static final int MAX_LENGTH = 64;

    /** 常见弱口令（小写比较）。只收高频且长度 ≥ 8 的，短口令已被长度规则挡住。 */
    private static final Set<String> WEAK_PASSWORDS = Set.of(
            "12345678", "123456789", "1234567890", "87654321",
            "password", "password1", "password123", "passw0rd",
            "qwerty123", "qwertyuiop", "1qaz2wsx", "zaq12wsx",
            "abcd1234", "abc12345", "a1234567", "1234abcd",
            "11111111", "00000000", "88888888", "66666666",
            "iloveyou", "admin123", "administrator", "letmein1",
            "welcome1", "welcome123", "changeme", "p@ssw0rd"
    );

    private PasswordPolicy() {
    }

    /**
     * 校验密码强度。
     *
     * @param password 明文密码（尚未哈希）
     * @return {@code null} 表示通过；否则是给用户看的中文原因
     */
    public static String check(String password) {
        if (password == null || password.isBlank()) {
            return "密码不能为空";
        }
        if (password.length() < MIN_LENGTH) {
            return "密码长度至少 " + MIN_LENGTH + " 个字符";
        }
        if (password.length() > MAX_LENGTH) {
            return "密码长度不能超过 " + MAX_LENGTH + " 个字符";
        }
        String lower = password.toLowerCase(Locale.ROOT);
        if (WEAK_PASSWORDS.contains(lower)) {
            return "密码过于简单，请更换更复杂的密码";
        }
        char first = password.charAt(0);
        boolean allSame = password.chars().allMatch(ch -> ch == first);
        if (allSame) {
            return "密码不能是重复字符";
        }
        return null;
    }
}
