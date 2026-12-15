package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 解绑邮箱请求体（{@code POST /api/v1/auth/unbind-email}）。
 *
 * <p>需提供当前已绑定邮箱的验证码（type=unbind_email），且账号已绑定手机号。</p>
 */
public class UnbindEmailRequest {

    /** 当前绑定邮箱收到的验证码（type=unbind_email）。 */
    @NotBlank(message = "不能为空")
    private String emailCode;

    public String getEmailCode() {
        return emailCode;
    }

    public void setEmailCode(String emailCode) {
        this.emailCode = emailCode;
    }
}
