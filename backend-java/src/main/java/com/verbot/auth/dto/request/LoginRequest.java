package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 用户登录请求体（三种方式合一）。
 *
 * <p>用途：{@code POST /api/v1/auth/login} 的入参，由 {@code method} 字段区分三种登录方式。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code LoginRequestPassword} /
 * {@code LoginRequestPhone} / {@code LoginRequestEmail}（契约中为 {@code oneOf} 三选一）。</p>
 *
 * <p>设计说明：契约用 {@code oneOf} 表达三种互斥请求体；Java 侧用单一 DTO 承载，
 * 按 method 分派分支，分支内的字段必填校验在 Service 内完成（见
 * {@code AuthServiceImpl#login} 的 TODO(P1)）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code phone_code} / {@code email_code}）。</p>
 */
public class LoginRequest {

    /** 登录方式：password（账号+密码）/ phone（手机号+验证码）/ email（邮箱+验证码）。 */
    @NotBlank(message = "不能为空")
    private String method;

    /** method=password 时必填：注册时填写的账号。 */
    private String username;

    /** method=password 时必填：密码。 */
    private String password;

    /** method=phone 时必填：已注册的手机号。 */
    private String phone;

    /** method=phone 时必填：手机验证码（type=login）。 */
    private String phoneCode;

    /** method=email 时必填：已绑定的邮箱。 */
    private String email;

    /** method=email 时必填：邮箱验证码（type=login）。 */
    private String emailCode;

    public String getMethod() {
        return method;
    }

    public void setMethod(String method) {
        this.method = method;
    }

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
}