package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 解绑手机号请求体（{@code POST /api/v1/auth/unbind-phone}）。
 *
 * <p>需提供当前已绑定手机号的验证码（type=unbind_phone），且账号已绑定邮箱。</p>
 */
public class UnbindPhoneRequest {

    /** 当前绑定手机号收到的验证码（type=unbind_phone）。 */
    @NotBlank(message = "不能为空")
    private String phoneCode;

    public String getPhoneCode() {
        return phoneCode;
    }

    public void setPhoneCode(String phoneCode) {
        this.phoneCode = phoneCode;
    }
}
