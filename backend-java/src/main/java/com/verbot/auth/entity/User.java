package com.verbot.auth.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDate;
import java.time.LocalDateTime;

/**
 * 用户实体，映射表 {@code users}。
 *
 * <p>用途：注册/登录/绑定邮箱/注销等认证流程的数据载体。</p>
 *
 * <p>依据契约：{@code database/schema.sql} users 表定义、
 * {@code doc/架构决策记录.md §六 数据归属（D2/D6）}。</p>
 *
 * <p>命名说明（硬约束）：Java 字段一律 camelCase，MyBatis-Plus 依赖
 * {@code map-underscore-to-camel-case} 完成与 snake_case 列名的映射；
 * 严禁为了对齐列名把 Java 字段写成下划线形式。</p>
 *
 * <p>安全说明：{@code passwordHash} 只存 BCrypt 哈希（cost=10），永不落库明文，
 * 也不得出现在任何日志或对外响应中。</p>
 */
@TableName("users")
public class User {

    /** 用户 ID，主键（BIGINT UNSIGNED AUTO_INCREMENT）。 */
    @TableId(type = IdType.AUTO)
    private Long id;

    /** 账号（类似昵称，3-50 字符，全局唯一）。 */
    private String username;

    /** BCrypt 加密后的密码哈希。 */
    private String passwordHash;

    /** 手机号（注册必填，登录/找回密码凭证）。 */
    private String phone;

    /** 手机号国际区号，默认 +86。 */
    private String phoneCode;

    /** 手机号完成验证的时间。 */
    private LocalDateTime phoneVerifiedAt;

    /** 邮箱（可选绑定；未绑定时为 NULL）。 */
    private String email;

    /** 邮箱完成验证的时间。 */
    private LocalDateTime emailVerifiedAt;

    /** 头像文件路径。 */
    private String avatarUrl;

    /** 生日（可选；填写时由注册流程校验早于今天且年龄大于 8 岁）。 */
    private LocalDate birthday;

    /** 账号状态：1=正常 0=禁用。 */
    private Integer status;

    /** 注销标记：1=已注销（软注销）。 */
    private Boolean isDeleted;

    /** 注销时间（软注销起算，保留 30 天后物理清除）。 */
    private LocalDateTime deletedAt;

    /** 创建时间（DB 默认值写入，Java 侧保持 null 以走数据库默认）。 */
    private LocalDateTime createdAt;

    /** 更新时间（DB 默认值写入）。 */
    private LocalDateTime updatedAt;

    /** 最后登录时间。 */
    private LocalDateTime lastLoginAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getUsername() {
        return username;
    }

    public void setUsername(String username) {
        this.username = username;
    }

    public String getPasswordHash() {
        return passwordHash;
    }

    public void setPasswordHash(String passwordHash) {
        this.passwordHash = passwordHash;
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

    public LocalDateTime getPhoneVerifiedAt() {
        return phoneVerifiedAt;
    }

    public void setPhoneVerifiedAt(LocalDateTime phoneVerifiedAt) {
        this.phoneVerifiedAt = phoneVerifiedAt;
    }

    public String getEmail() {
        return email;
    }

    public void setEmail(String email) {
        this.email = email;
    }

    public LocalDateTime getEmailVerifiedAt() {
        return emailVerifiedAt;
    }

    public void setEmailVerifiedAt(LocalDateTime emailVerifiedAt) {
        this.emailVerifiedAt = emailVerifiedAt;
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

    public Integer getStatus() {
        return status;
    }

    public void setStatus(Integer status) {
        this.status = status;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }

    public LocalDateTime getDeletedAt() {
        return deletedAt;
    }

    public void setDeletedAt(LocalDateTime deletedAt) {
        this.deletedAt = deletedAt;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }

    public LocalDateTime getLastLoginAt() {
        return lastLoginAt;
    }

    public void setLastLoginAt(LocalDateTime lastLoginAt) {
        this.lastLoginAt = lastLoginAt;
    }
}