package com.verbot.agent.client.dto;

/**
 * Python 内部快照 checkpoint 摘要，对应
 * {@code python-internal.yaml#InternalSnapshotCheckpoint}（Wave 2，只读）。
 *
 * <p>{@code createdAt} 保留 Python 原文（可能带时区），由上层服务容错解析。</p>
 */
public class PythonSnapshotCheckpoint {

    private String checkpointId;

    private String turnId;

    /**
     * 来源 run_id。内部契约当前未列出该字段，但 manifest 可能携带；
     * 声明为可选以免严格反序列化失败，缺失时保持 null（不伪造）。
     */
    private String runId;

    private String createdAt;

    private String status;

    private Integer fileCount;

    private PythonSnapshotCounts changeCounts;

    private String revertedAt;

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

    public String getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(String createdAt) {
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

    public PythonSnapshotCounts getChangeCounts() {
        return changeCounts;
    }

    public void setChangeCounts(PythonSnapshotCounts changeCounts) {
        this.changeCounts = changeCounts;
    }

    public String getRevertedAt() {
        return revertedAt;
    }

    public void setRevertedAt(String revertedAt) {
        this.revertedAt = revertedAt;
    }
}