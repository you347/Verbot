package com.verbot.auth.dto.request;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/**
 * 重置密码请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/reset-password} 的入参（忘记密码场景，免登录）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.ResetPasswordRequest}；
 * 支持手机号或邮箱二选一 + 对应验证码找回密码。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code phone_code} / {@code email_code} / {@code new_password}）。</p>
 */
public class ResetPasswordRequest {

    /** 已注册的手机号（与邮箱二选一）。 */
    @Pattern(regexp = "^$|^1[3-9]\\d{9}$", message = "手机号格式错误")
    private String phone;

    /** 手机验证码（type=reset_password；使用手机号找回时必填）。 */
    private String phoneCode;

    /** 已注册（已绑定）的邮箱（与手机号二选一）。 */
    @Email(message = "邮箱格式错误")
    private String email;

    /** 邮箱验证码（type=reset_password；使用邮箱找回时必填）。 */
    private String emailCode;

    /** 新密码，8-64 字符（弱口令由 PasswordPolicy 拦截）。 */
    @NotBlank(message = "不能为空")
    @Size(min = 8, max = 64, message = "长度需为 8-64 个字符")
    private String newPassword;

    public String getPhone() {
        return phone;
    }

    public void setPhone(String phone) {
        this.phone = phone;
    }

    public String getPhoneCode() {
        return phoneCode;
    }

    public void setPhoneCode(String phoneCode) {
        this.phoneCode = phoneCode;
    }

    public String getEmail() {
        return email;
    }

    public void setEmail(String email) {
        this.email = email;
    }

    public String getEmailCode() {
        return emailCode;
    }

    public void setEmailCode(String emailCode) {
        this.emailCode = emailCode;
    }

    public String getNewPassword() {
        return newPassword;
    }

    public void setNewPassword(String newPassword) {
        this.newPassword = newPassword;
    }
}
