package com.verbot.autonomy.outbox.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * Autonomy Kernel 投递箱实体，映射表 {@code agent_outbox}（K-J2 · AA-10）。
 *
 * <p>字段与迁移脚本 {@code database/migrations/2026-11-28_autonomy_kernel.sql} 一致：
 * {@code dedupe_key CHAR(64)} 唯一（生产者提供）；{@code status} 为
 * {@code pending/sent/failed/dead}；{@code next_attempt_at} 是投递器到期扫描依据；
 * {@code expires_at} 到期后不再投递；{@code attempts/last_error} 记录重试。</p>
 *
 * <p><b>正文边界</b>：{@code body} 只留本表（用户本人可见），不入事件、不出日志；
 * {@code last_error} 只存脱敏摘要（≤512）。</p>
 */
@TableName("agent_outbox")
public class AgentOutbox {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    /** daymind/ws/tauri/inbox。 */
    private String channel;

    /** high/normal/low。 */
    private String priority;

    private String title;

    /** 消息正文（只留本表；不入事件/日志）。 */
    private String body;

    /** 生产者提供的去重/合并键（64 位小写十六进制；UNIQUE）。 */
    private String dedupeKey;

    private String status;

    private LocalDateTime nextAttemptAt;

    private LocalDateTime expiresAt;

    private Long relatedTaskId;

    private Integer attempts;

    /** 最近一次投递失败摘要（脱敏；≤512）。 */
    private String lastError;

    private LocalDateTime sentAt;

    private LocalDateTime createdAt;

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

    public String getChannel() {
        return channel;
    }

    public void setChannel(String channel) {
        this.channel = channel;
    }

    public String getPriority() {
        return priority;
    }

    public void setPriority(String priority) {
        this.priority = priority;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getBody() {
        return body;
    }

    public void setBody(String body) {
        this.body = body;
    }

    public String getDedupeKey() {
        return dedupeKey;
    }

    public void setDedupeKey(String dedupeKey) {
        this.dedupeKey = dedupeKey;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public LocalDateTime getNextAttemptAt() {
        return nextAttemptAt;
    }

    public void setNextAttemptAt(LocalDateTime nextAttemptAt) {
        this.nextAttemptAt = nextAttemptAt;
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
    }

    public Long getRelatedTaskId() {
        return relatedTaskId;
    }

    public void setRelatedTaskId(Long relatedTaskId) {
        this.relatedTaskId = relatedTaskId;
    }

    public Integer getAttempts() {
        return attempts;
    }

    public void setAttempts(Integer attempts) {
        this.attempts = attempts;
    }

    public String getLastError() {
        return lastError;
    }

    public void setLastError(String lastError) {
        this.lastError = lastError;
    }

    public LocalDateTime getSentAt() {
        return sentAt;
    }

    public void setSentAt(LocalDateTime sentAt) {
        this.sentAt = sentAt;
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