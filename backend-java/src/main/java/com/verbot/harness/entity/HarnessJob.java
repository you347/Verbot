package com.verbot.harness.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * Harness 后台 Job 实体，映射表 {@code harness_jobs}（H3A-J · R-Batch3A-规划 §3.1）。
 *
 * <p>主键 {@code job_id} 为 Java 生成的 UUID（{@link IdType#INPUT}）；Python 不直连本表，
 * 只经 {@code /api/v1/internal/harness/jobs/**} 读写。字段语义见迁移脚本
 * {@code database/migrations/2026-11-28_harness_jobs.sql}。</p>
 *
 * <p>安全边界：{@code workerId/fencingToken/containerName/leaseExpiresAt/spoolRef} 属内部字段，
 * 公共 DTO（{@code com.verbot.harness.dto} 的 Job*）不得输出；只有内部 DTO 才允许。</p>
 */
@TableName("harness_jobs")
public class HarnessJob {

    @TableId(type = IdType.INPUT)
    private String jobId;

    private String idempotencyKey;

    private Long taskId;

    private String runId;

    private String retryOfJobId;

    private Integer retryDepth;

    private Long agentId;

    private Long userId;

    private String tool;

    private String argsHash;

    private String argsPreview;

    private String state;

    private Integer attemptNo;

    private Integer timeoutSeconds;

    private String containerName;

    private String workerId;

    private String fencingToken;

    private LocalDateTime leaseExpiresAt;

    private Integer exitCode;

    private Boolean timedOut;

    private Boolean cancelled;

    private Boolean truncated;

    private Long stdoutBytes;

    private Long stderrBytes;

    private String spoolRef;

    private String errorCode;

    private String errorMessage;

    private LocalDateTime cancelRequestedAt;

    private LocalDateTime createdAt;

    private LocalDateTime startedAt;

    private LocalDateTime finishedAt;

    private LocalDateTime outputRetentionUntil;

    public String getJobId() {
        return jobId;
    }

    public void setJobId(String jobId) {
        this.jobId = jobId;
    }

    public String getIdempotencyKey() {
        return idempotencyKey;
    }

    public void setIdempotencyKey(String idempotencyKey) {
        this.idempotencyKey = idempotencyKey;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public String getRetryOfJobId() {
        return retryOfJobId;
    }

    public void setRetryOfJobId(String retryOfJobId) {
        this.retryOfJobId = retryOfJobId;
    }

    public Integer getRetryDepth() {
        return retryDepth;
    }

    public void setRetryDepth(Integer retryDepth) {
        this.retryDepth = retryDepth;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getTool() {
        return tool;
    }

    public void setTool(String tool) {
        this.tool = tool;
    }

    public String getArgsHash() {
        return argsHash;
    }

    public void setArgsHash(String argsHash) {
        this.argsHash = argsHash;
    }

    public String getArgsPreview() {
        return argsPreview;
    }

    public void setArgsPreview(String argsPreview) {
        this.argsPreview = argsPreview;
    }

    public String getState() {
        return state;
    }

    public void setState(String state) {
        this.state = state;
    }

    public Integer getAttemptNo() {
        return attemptNo;
    }

    public void setAttemptNo(Integer attemptNo) {
        this.attemptNo = attemptNo;
    }

    public Integer getTimeoutSeconds() {
        return timeoutSeconds;
    }

    public void setTimeoutSeconds(Integer timeoutSeconds) {
        this.timeoutSeconds = timeoutSeconds;
    }

    public String getContainerName() {
        return containerName;
    }

    public void setContainerName(String containerName) {
        this.containerName = containerName;
    }

    public String getWorkerId() {
        return workerId;
    }

    public void setWorkerId(String workerId) {
        this.workerId = workerId;
    }

    public String getFencingToken() {
        return fencingToken;
    }

    public void setFencingToken(String fencingToken) {
        this.fencingToken = fencingToken;
    }

    public LocalDateTime getLeaseExpiresAt() {
        return leaseExpiresAt;
    }

    public void setLeaseExpiresAt(LocalDateTime leaseExpiresAt) {
        this.leaseExpiresAt = leaseExpiresAt;
    }

    public Integer getExitCode() {
        return exitCode;
    }

    public void setExitCode(Integer exitCode) {
        this.exitCode = exitCode;
    }

    public Boolean getTimedOut() {
        return timedOut;
    }

    public void setTimedOut(Boolean timedOut) {
        this.timedOut = timedOut;
    }

    public Boolean getCancelled() {
        return cancelled;
    }

    public void setCancelled(Boolean cancelled) {
        this.cancelled = cancelled;
    }

    public Boolean getTruncated() {
        return truncated;
    }

    public void setTruncated(Boolean truncated) {
        this.truncated = truncated;
    }

    public Long getStdoutBytes() {
        return stdoutBytes;
    }

    public void setStdoutBytes(Long stdoutBytes) {
        this.stdoutBytes = stdoutBytes;
    }

    public Long getStderrBytes() {
        return stderrBytes;
    }

    public void setStderrBytes(Long stderrBytes) {
        this.stderrBytes = stderrBytes;
    }

    public String getSpoolRef() {
        return spoolRef;
    }

    public void setSpoolRef(String spoolRef) {
        this.spoolRef = spoolRef;
    }

    public String getErrorCode() {
        return errorCode;
    }

    public void setErrorCode(String errorCode) {
        this.errorCode = errorCode;
    }

    public String getErrorMessage() {
        return errorMessage;
    }

    public void setErrorMessage(String errorMessage) {
        this.errorMessage = errorMessage;
    }

    public LocalDateTime getCancelRequestedAt() {
        return cancelRequestedAt;
    }

    public void setCancelRequestedAt(LocalDateTime cancelRequestedAt) {
        this.cancelRequestedAt = cancelRequestedAt;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public void setStartedAt(LocalDateTime startedAt) {
        this.startedAt = startedAt;
    }

    public LocalDateTime getFinishedAt() {
        return finishedAt;
    }

    public void setFinishedAt(LocalDateTime finishedAt) {
        this.finishedAt = finishedAt;
    }

    public LocalDateTime getOutputRetentionUntil() {
        return outputRetentionUntil;
    }

    public void setOutputRetentionUntil(LocalDateTime outputRetentionUntil) {
        this.outputRetentionUntil = outputRetentionUntil;
    }
}