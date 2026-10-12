package com.verbot.user.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 更新用户信息请求体，对应 {@code contracts/openapi/java-api.yaml#UserProfileUpdateRequest}（文档 3.4）。
 *
 * <p>所有字段可选、部分更新；仅对非 null 字段生效。</p>
 *
 * <p>说明：{@code email} 仅用于识别「是否尝试改邮箱」，实际重绑走
 * {@code POST /api/v1/auth/bind-email}（需验证码），本端不直接改邮箱。</p>
 */
public class UserProfileUpdateRequest {

    /** 修改账号名（全局唯一性校验）。 */
    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String username;

    /** 重新绑定邮箱（需验证码，本端不直接改）。 */
    private String email;

    /** 头像文件路径。 */
    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String avatarUrl;

    public String getUsername() {
        return username;
    }

    public void setUsername(String username) {
        this.username = username;
    }

    public String getEmail() {
        return email;
    }

    public void setEmail(String email) {
        this.email = email;
    }

    public String getAvatarUrl() {
        return avatarUrl;
    }

    public void setAvatarUrl(String avatarUrl) {
        this.avatarUrl = avatarUrl;
    }
}