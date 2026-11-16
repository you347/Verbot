package com.verbot.task.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 任务执行实例实体，映射表 {@code task_runs}（运行态唯一真源，P5/V2）。
 *
 * <p>依据：{@code database/migrations/2026-11-12_runtime_foundation.sql} §2、
 * {@code ds-superAgent/AGENT-EXECUTION-SPEC.md} §4.2。</p>
 *
 * <p>状态：{@code pending}（已下发未确认）/ {@code running}（Python 已上报或在跑）/
 * {@code ended}（含 completed/error/cancelled/restarted/revoked/superseded 等原因，见 {@code endedReason}）。</p>
 */
@TableName("task_runs")
public class TaskRun {

    @TableId(type = IdType.AUTO)
    private Long id;

    /** 运行 ID（UUID，36 字符），跨进程唯一。 */
    private String runId;

    private Long taskId;

    /** 第几次执行，从 1 开始。 */
    private Integer attemptNo;

    /** pending/running/ended。 */
    private String state;

    private LocalDateTime startedAt;

    private LocalDateTime endedAt;

    /** completed/error/cancelled/restarted/revoked/superseded。 */
    private String endedReason;

    /** run 的最后一次报告状态。 */
    private String reportStatus;

    private String reportSummary;

    private LocalDateTime reportAt;

    /** Python 心跳；超过 90 秒视为失联。 */
    private LocalDateTime heartbeatAt;

    /** 执行主机名。 */
    private String host;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public Integer getAttemptNo() {
        return attemptNo;
    }

    public void setAttemptNo(Integer attemptNo) {
        this.attemptNo = attemptNo;
    }

    public String getState() {
        return state;
    }

    public void setState(String state) {
        this.state = state;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public void setStartedAt(LocalDateTime startedAt) {
        this.startedAt = startedAt;
    }

    public LocalDateTime getEndedAt() {
        return endedAt;
    }

    public void setEndedAt(LocalDateTime endedAt) {
        this.endedAt = endedAt;
    }

    public String getEndedReason() {
        return endedReason;
    }

    public void setEndedReason(String endedReason) {
        this.endedReason = endedReason;
    }

    public String getReportStatus() {
        return reportStatus;
    }

    public void setReportStatus(String reportStatus) {
        this.reportStatus = reportStatus;
    }

    public String getReportSummary() {
        return reportSummary;
    }

    public void setReportSummary(String reportSummary) {
        this.reportSummary = reportSummary;
    }

    public LocalDateTime getReportAt() {
        return reportAt;
    }

    public void setReportAt(LocalDateTime reportAt) {
        this.reportAt = reportAt;
    }

    public LocalDateTime getHeartbeatAt() {
        return heartbeatAt;
    }

    public void setHeartbeatAt(LocalDateTime heartbeatAt) {
        this.heartbeatAt = heartbeatAt;
    }

    public String getHost() {
        return host;
    }

    public void setHost(String host) {
        this.host = host;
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
