package com.verbot.auth.dto.request;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Past;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

import java.time.LocalDate;

/**
 * 用户注册请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/register} 的入参。手机号与邮箱均不强制绑定：
 * 填写手机号时校验 {@code phone + phone_code}，否则校验 {@code email + email_code}，
 * 两者至少提供一组。邮箱字段若随手机号注册一并填写则作为未验证的可选绑定。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.RegisterRequest}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code phone_code} 等）。</p>
 */
public class RegisterRequest {

    /** 账号（类似昵称，3-50 字符，全局唯一）。 */
    @NotBlank(message = "不能为空")
    @Size(min = 3, max = 50, message = "长度需为 3-50 个字符")
    private String username;

    /** 密码（8-64 字符，BCrypt 加密存储；弱口令由 PasswordPolicy 拦截）。 */
    @NotBlank(message = "不能为空")
    @Size(min = 8, max = 64, message = "长度需为 8-64 个字符")
    private String password;

    /** 手机号（可选；填写时须为大陆 11 位，验证码通过 send-code 获取，type=register）。 */
    @Pattern(regexp = "^$|^1[3-9]\\d{9}$", message = "手机号格式错误")
    private String phone;

    /** 手机验证码（填写手机号时必填）。 */
    private String phoneCode;

    /** 邮箱（可选；未填写手机号时必填，用于注册与登录/找回密码）。 */
    @Email(message = "邮箱格式错误")
    private String email;

    /** 邮箱验证码（未填写手机号、使用邮箱注册时必填）。 */
    private String emailCode;

    /** 生日（可选；填写时必须早于今天且年龄大于 8 岁，由注册服务进一步校验）。 */
    @Past(message = "生日必须早于今天")
    private LocalDate birthday;

    public String getUsername() {
        return username;
    }

    public void setUsername(String username) {
        this.username = username;
    }

    public String getPassword() {
        return password;
    }

    public void setPassword(String password) {
        this.password = password;
    }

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

    public LocalDate getBirthday() {
        return birthday;
    }

    public void setBirthday(LocalDate birthday) {
        this.birthday = birthday;
    }
}
