package com.verbot.agent.client.dto;

import java.util.List;

/**
 * Python 内部单 checkpoint 详情响应的 {@code data}，对应
 * {@code python-internal.yaml#InternalTaskSnapshotData}（Wave 2，只读）。
 */
public class PythonTaskSnapshotData {

    private long taskId;

    private String checkpointId;

    private String turnId;

    private String createdAt;

    private List<PythonSnapshotFile> files;

    private String diff;

    private boolean truncated;

    public long getTaskId() {
        return taskId;
    }

    public void setTaskId(long taskId) {
        this.taskId = taskId;
    }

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

    public String getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(String createdAt) {
        this.createdAt = createdAt;
    }

    public List<PythonSnapshotFile> getFiles() {
        return files;
    }

    public void setFiles(List<PythonSnapshotFile> files) {
        this.files = files;
    }

    public String getDiff() {
        return diff;
    }

    public void setDiff(String diff) {
        this.diff = diff;
    }

    public boolean isTruncated() {
        return truncated;
    }

    public void setTruncated(boolean truncated) {
        this.truncated = truncated;
    }
}