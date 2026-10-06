package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/**
 * 通过手机验证码重置密码请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/reset-password} 的入参（忘记密码场景，免登录）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.ResetPasswordRequest}；
 * {@code doc/架构决策记录.md §十五 第 8 条}（找回密码走手机号 + 验证码）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code phone_code} / {@code new_password}）。</p>
 */
public class ResetPasswordRequest {

    /** 已注册的手机号。 */
    @NotBlank(message = "不能为空")
    @Pattern(regexp = "^1[3-9]\\d{9}$", message = "手机号格式错误")
    private String phone;

    /** 手机验证码（type=reset_password）。 */
    @NotBlank(message = "不能为空")
    private String phoneCode;

    /** 新密码，6-32 字符。 */
    @NotBlank(message = "不能为空")
    @Size(min = 6, max = 32, message = "长度需为 6-32 个字符")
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

    public String getNewPassword() {
        return newPassword;
    }

    public void setNewPassword(String newPassword) {
        this.newPassword = newPassword;
    }
}