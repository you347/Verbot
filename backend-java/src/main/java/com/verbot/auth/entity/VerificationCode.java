package com.verbot.auth.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 验证码实体，映射表 {@code verification_codes}（短信/邮箱通用）。
 *
 * <p>用途：支撑 send-code 与注册、登录、重置密码、绑定邮箱四类校验流程。</p>
 *
 * <p>依据契约：{@code database/schema.sql} verification_codes 表定义、
 * {@code doc/架构决策记录.md D22 / §15 第 8 条}（6 位数字 / 5 分钟有效 / 只存 SHA-256 摘要 /
 * 失败 5 次作废 / 同 target+scene 60 秒内不可重复发送）。</p>
 *
 * <p>命名说明（硬约束）：Java 字段 camelCase，由 MyBatis-Plus 映射到 snake_case 列名。</p>
 *
 * <p>安全说明：{@code codeHash} 存验证码明文的 SHA-256 十六进制摘要（CHAR(64)），
 * <b>严禁存明文</b>；验证码明文只在生成时短暂存在于内存。</p>
 */
@TableName("verification_codes")
public class VerificationCode {

    /** 验证码记录 ID，主键。 */
    @TableId(type = IdType.AUTO)
    private Long id;

    /** 关联用户 ID（注册场景用户尚未创建，为 null）。 */
    private Long userId;

    /** 接收方：手机号或邮箱。 */
    private String target;

    /** 接收方类型：phone/email。 */
    private String targetType;

    /** 用途：register/login/reset_password/bind_email。 */
    private String scene;

    /** 验证码明文的 SHA-256 十六进制摘要。 */
    private String codeHash;

    /** 过期时间（签发后 5 分钟）。 */
    private LocalDateTime expiresAt;

    /** 是否已核销：true=已使用（同一码不可复用）。 */
    private Boolean used;

    /** 核销时间。 */
    private LocalDateTime usedAt;

    /** 已校验失败次数（达到 5 次即作废）。 */
    private Integer attempts;

    /** 签发请求来源 IP（IPv4/IPv6），用于风控限流。 */
    private String sendIp;

    /** 创建时间（DB 默认值写入）。 */
    private LocalDateTime createdAt;

    /** 更新时间（DB 默认值写入）。 */
    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getTarget() {
        return target;
    }

    public void setTarget(String target) {
        this.target = target;
    }

    public String getTargetType() {
        return targetType;
    }

    public void setTargetType(String targetType) {
        this.targetType = targetType;
    }

    public String getScene() {
        return scene;
    }

    public void setScene(String scene) {
        this.scene = scene;
    }

    public String getCodeHash() {
        return codeHash;
    }

    public void setCodeHash(String codeHash) {
        this.codeHash = codeHash;
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
    }

    public Boolean getUsed() {
        return used;
    }

    public void setUsed(Boolean used) {
        this.used = used;
    }

    public LocalDateTime getUsedAt() {
        return usedAt;
    }

    public void setUsedAt(LocalDateTime usedAt) {
        this.usedAt = usedAt;
    }

    public Integer getAttempts() {
        return attempts;
    }

    public void setAttempts(Integer attempts) {
        this.attempts = attempts;
    }

    public String getSendIp() {
        return sendIp;
    }

    public void setSendIp(String sendIp) {
        this.sendIp = sendIp;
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
}