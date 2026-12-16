package com.verbot.auth.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 修改密码请求体（需旧密码验证）。
 *
 * <p>用途：{@code PUT /api/v1/auth/password} 的入参（需携带当前有效 Token）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} → {@code components.schemas.ChangePasswordRequest}。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code old_password} / {@code new_password}）。</p>
 */
public class ChangePasswordRequest {

    /** 旧密码。 */
    @NotBlank(message = "不能为空")
    private String oldPassword;

    /** 新密码，8-64 字符（弱口令由 PasswordPolicy 拦截）。 */
    @NotBlank(message = "不能为空")
    @Size(min = 8, max = 64, message = "长度需为 8-64 个字符")
    private String newPassword;

    public String getOldPassword() {
        return oldPassword;
    }

    public void setOldPassword(String oldPassword) {
        this.oldPassword = oldPassword;
    }

    public String getNewPassword() {
        return newPassword;
    }

    public void setNewPassword(String newPassword) {
        this.newPassword = newPassword;
    }
}