package com.verbot.auth.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 设备授权码实体，映射表 {@code device_authorizations}（P2.5）。
 *
 * <p>用途：支撑「网页端登录 → 授权同步到本地」的设备码流程（参考 RFC 8628）：
 * 本地客户端申请 device_code/user_code，用户在网页端登录并确认授权，
 * 本地按 interval 轮询领取 JWT Token。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第二节 auth 的
 * {@code /api/v1/auth/device/**}；{@code database/schema.sql} 第九节
 * {@code device_authorizations} 表。</p>
 *
 * <p>命名说明：Java 字段 camelCase，由 {@code map-underscore-to-camel-case}
 * 映射列名（{@code interval_secs} → {@code intervalSecs}）。</p>
 */
@TableName("device_authorizations")
public class DeviceAuthorization {

    @TableId(type = IdType.AUTO)
    private Long id;

    /** 设备码（长随机串，本地客户端轮询用，保密）。 */
    private String deviceCode;

    /** 用户码（人读短码，形如 ABCD-EFGH）。 */
    private String userCode;

    /** 授权用户 ID（未授权时为空）。 */
    private Long userId;

    /** 客户端名称（展示在网页端确认页）。 */
    private String clientName;

    /** 状态：pending/approved/denied/expired/consumed。 */
    private String status;

    /** 客户端轮询间隔（秒）。 */
    private Integer intervalSecs;

    /** 设备码过期时间。 */
    private LocalDateTime expiresAt;

    /** 授权确认时间。 */
    private LocalDateTime approvedAt;

    /** Token 领取时间（领取后置 consumed，防重放）。 */
    private LocalDateTime consumedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getDeviceCode() {
        return deviceCode;
    }

    public void setDeviceCode(String deviceCode) {
        this.deviceCode = deviceCode;
    }

    public String getUserCode() {
        return userCode;
    }

    public void setUserCode(String userCode) {
        this.userCode = userCode;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getClientName() {
        return clientName;
    }

    public void setClientName(String clientName) {
        this.clientName = clientName;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getIntervalSecs() {
        return intervalSecs;
    }

    public void setIntervalSecs(Integer intervalSecs) {
        this.intervalSecs = intervalSecs;
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
    }

    public LocalDateTime getApprovedAt() {
        return approvedAt;
    }

    public void setApprovedAt(LocalDateTime approvedAt) {
        this.approvedAt = approvedAt;
    }

    public LocalDateTime getConsumedAt() {
        return consumedAt;
    }

    public void setConsumedAt(LocalDateTime consumedAt) {
        this.consumedAt = consumedAt;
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