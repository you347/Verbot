package com.verbot.harness.recovery.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 任务运行恢复记录实体，映射表 {@code task_run_recoveries}（H3-01 · Harness Phase 3）。
 *
 * <p>一行 = 一次「恢复尝试」：{@code source_run_id} 被恢复到 {@code target_run_id}，
 * 由 {@code status} 状态机（{@link com.verbot.harness.recovery.service.RecoveryState}）
 * 驱动 claim/dispatch/run/收口。字段语义见迁移脚本
 * {@code database/migrations/2026-12-01_task_run_recoveries.sql}。</p>
 *
 * <p>安全边界：{@code claimedBy/leaseUntil} 是内部租约字段，不对公共 API 输出；
 * 本卡不产出 DTO/Controller（H3-03 再按需开放），故无公共视图。</p>
 */
@TableName("task_run_recoveries")
public class TaskRunRecovery {

    @TableId(type = IdType.AUTO)
    private Long id;

    private String recoveryId;

    private Long taskId;

    private Long userId;

    private String sourceRunId;

    private String targetRunId;

    private String reason;

    /** 恢复策略（H3-02 白名单：仅 {@code waiting_input_rehang}）。 */
    private String policy;

    private String status;

    private String dedupKey;

    private String claimedBy;

    private LocalDateTime leaseUntil;

    private Integer attempts;

    private String lastError;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getRecoveryId() {
        return recoveryId;
    }

    public void setRecoveryId(String recoveryId) {
        this.recoveryId = recoveryId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getSourceRunId() {
        return sourceRunId;
    }

    public void setSourceRunId(String sourceRunId) {
        this.sourceRunId = sourceRunId;
    }

    public String getTargetRunId() {
        return targetRunId;
    }

    public void setTargetRunId(String targetRunId) {
        this.targetRunId = targetRunId;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }

    public String getPolicy() {
        return policy;
    }

    public void setPolicy(String policy) {
        this.policy = policy;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getDedupKey() {
        return dedupKey;
    }

    public void setDedupKey(String dedupKey) {
        this.dedupKey = dedupKey;
    }

    public String getClaimedBy() {
        return claimedBy;
    }

    public void setClaimedBy(String claimedBy) {
        this.claimedBy = claimedBy;
    }

    public LocalDateTime getLeaseUntil() {
        return leaseUntil;
    }

    public void setLeaseUntil(LocalDateTime leaseUntil) {
        this.leaseUntil = leaseUntil;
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