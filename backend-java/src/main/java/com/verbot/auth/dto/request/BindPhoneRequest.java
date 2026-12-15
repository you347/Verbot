package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 绑定手机号请求体（{@code POST /api/v1/auth/bind-phone}）。
 *
 * <p>校验新手机号验证码（type=bind_phone）与手机号唯一性后写入绑定。</p>
 */
public class BindPhoneRequest {

    /** 待绑定手机号。 */
    @NotBlank(message = "不能为空")
    private String phone;

    /** 手机验证码（type=bind_phone）。 */
    @NotBlank(message = "不能为空")
    private String phoneCode;

    /** 手机号地区码，默认 +86。 */
    private String areaCode;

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

    public String getAreaCode() {
        return areaCode;
    }

    public void setAreaCode(String areaCode) {
        this.areaCode = areaCode;
    }
}
