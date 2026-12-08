package com.verbot.task.dto.response;

import java.time.LocalDateTime;

/**
 * AG-4 工作区快照 checkpoint 摘要，对应 {@code java-api.yaml#ChangeCheckpoint}（Wave 2，只读）。
 *
 * <p>{@code runId} 只有 manifest 携带时才回填；当前内部契约未提供时保持 {@code null}，
 * 不伪造来源 run。</p>
 */
public class ChangeCheckpointData {

    private String checkpointId;

    private String turnId;

    /** 来源 run_id；manifest 无该字段时为 null。 */
    private String runId;

    private LocalDateTime createdAt;

    /** completed / partial（Python 原文）。 */
    private String status;

    private Integer fileCount;

    private ChangeCountsData changeCounts;

    /** 已回滚时间；null=未回滚（首版只读，不提供回滚入口）。 */
    private LocalDateTime revertedAt;

    private boolean diffAvailable;

    public String getCheckpointId() {
        return checkpointId;
    }

    public void setCheckpointId(String checkpointId) {
        this.checkpointId = checkpointId;
    }

    public String getTurnId() {
        return turnId;
    }

    public void setTurnId(String turnId) {
        this.turnId = turnId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getFileCount() {
        return fileCount;
    }

    public void setFileCount(Integer fileCount) {
        this.fileCount = fileCount;
    }

    public ChangeCountsData getChangeCounts() {
        return changeCounts;
    }

    public void setChangeCounts(ChangeCountsData changeCounts) {
        this.changeCounts = changeCounts;
    }

    public LocalDateTime getRevertedAt() {
        return revertedAt;
    }

    public void setRevertedAt(LocalDateTime revertedAt) {
        this.revertedAt = revertedAt;
    }

    public boolean isDiffAvailable() {
        return diffAvailable;
    }

    public void setDiffAvailable(boolean diffAvailable) {
        this.diffAvailable = diffAvailable;
    }
}