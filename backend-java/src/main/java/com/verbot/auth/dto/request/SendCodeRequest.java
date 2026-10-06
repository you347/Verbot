package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 发送验证码请求体。
 *
 * <p>用途：{@code POST /api/v1/auth/send-code} 的入参。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.SendCodeRequest}；
 * {@code doc/架构决策记录.md §十五 第 8 条}（同一 target+scene 60 秒内不可重复发送）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 JSON 由 Jackson 映射为 snake_case
 * （{@code target} / {@code type} / {@code area_code}）。</p>
 */
public class SendCodeRequest {

    /** 接收验证码的手机号或邮箱。 */
    @NotBlank(message = "不能为空")
    private String target;

    /** 用途：register/login/reset_password/bind_email。 */
    @NotBlank(message = "不能为空")
    private String type;

    /** 手机号地区码，默认 +86（仅手机号场景使用）。 */
    private String areaCode;

    public String getTarget() {
        return target;
    }

    public void setTarget(String target) {
        this.target = target;
    }

    public String getType() {
        return type;
    }

    public void setType(String type) {
        this.type = type;
    }

    public String getAreaCode() {
        return areaCode;
    }

    public void setAreaCode(String areaCode) {
        this.areaCode = areaCode;
    }
}