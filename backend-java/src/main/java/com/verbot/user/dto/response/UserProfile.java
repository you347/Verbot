package com.verbot.user.dto.response;

import java.time.LocalDate;

/**
 * 用户基本信息响应，对应 {@code contracts/openapi/java-api.yaml#UserProfile}（文档 3.3）。
 *
 * <p>命名说明：Java 字段保持 camelCase，对外由 Jackson 全局 snake_case 映射
 * （如 {@code userId} → {@code user_id}、{@code hasEmail} → {@code has_email}）。</p>
 *
 * <p>安全说明：本对象不含密码哈希等敏感字段。</p>
 */
public class UserProfile {

    /** 用户 ID。 */
    private Long userId;

    /** 账号（昵称）。 */
    private String username;

    /** 手机号。 */
    private String phone;

    /** 邮箱；未绑定时为 null。 */
    private String email;

    /** 是否已绑定邮箱（{@code email != null}）。 */
    private Boolean hasEmail;

    /** 头像文件路径；未设置时为 null。 */
    private String avatarUrl;

    /** 生日；未填写时为 null。 */
    private LocalDate birthday;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getUsername() {
        return username;
    }

    public void setUsername(String username) {
        this.username = username;
    }

    public String getPhone() {
        return phone;
    }

    public void setPhone(String phone) {
        this.phone = phone;
    }

    public String getEmail() {
        return email;
    }

    public void setEmail(String email) {
        this.email = email;
    }

    public Boolean getHasEmail() {
        return hasEmail;
    }

    public void setHasEmail(Boolean hasEmail) {
        this.hasEmail = hasEmail;
    }

    public String getAvatarUrl() {
        return avatarUrl;
    }

    public void setAvatarUrl(String avatarUrl) {
        this.avatarUrl = avatarUrl;
    }

    public LocalDate getBirthday() {
        return birthday;
    }

    public void setBirthday(LocalDate birthday) {
        this.birthday = birthday;
    }
}