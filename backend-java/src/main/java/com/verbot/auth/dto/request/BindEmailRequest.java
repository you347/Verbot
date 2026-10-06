package com.verbot.auth.dto.request;

import jakarta.validation.constraints.Email;
import jakarta.validation.constraints.NotBlank;

/**
 * 绑定邮箱请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/bind-email} 的入参（注册时跳过的邮箱可在此补绑）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.BindEmailRequest}；
 * {@code doc/架构决策记录.md §十五 第 8 条}（email 可选，推荐绑定）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code email_code}）。</p>
 *
 * <p>错误码提示：邮箱已被其他账号绑定时返回 40903。</p>
 */
public class BindEmailRequest {

    /** 邮箱地址（未被其他账号绑定）。 */
    @NotBlank(message = "不能为空")
    @Email(message = "邮箱格式错误")
    private String email;

    /** 邮箱验证码（type=bind_email）。 */
    @NotBlank(message = "不能为空")
    private String emailCode;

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