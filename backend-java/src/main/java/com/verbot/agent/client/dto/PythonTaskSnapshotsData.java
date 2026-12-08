package com.verbot.agent.client.dto;

import java.util.List;

/**
 * Python 内部快照列表响应的 {@code data}，对应
 * {@code python-internal.yaml#InternalTaskSnapshotsData}（Wave 2，只读）。
 *
 * <p>仅用于 Java -&gt; Python 内部通道，不直接对外。</p>
 */
public class PythonTaskSnapshotsData {

    private long taskId;

    private boolean available;

    private boolean snapshotEnabled;

    private String reasonCode;

    private List<PythonSnapshotCheckpoint> checkpoints;

    private boolean truncated;

    public long getTaskId() {
        return taskId;
    }

    public void setTaskId(long taskId) {
        this.taskId = taskId;
    }

    public boolean isAvailable() {
        return available;
    }

    public void setAvailable(boolean available) {
        this.available = available;
    }

    public boolean isSnapshotEnabled() {
        return snapshotEnabled;
    }

    public void setSnapshotEnabled(boolean snapshotEnabled) {
        this.snapshotEnabled = snapshotEnabled;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public void setReasonCode(String reasonCode) {
        this.reasonCode = reasonCode;
    }

    public List<PythonSnapshotCheckpoint> getCheckpoints() {
        return checkpoints;
    }

    public void setCheckpoints(List<PythonSnapshotCheckpoint> checkpoints) {
        this.checkpoints = checkpoints;
    }

    public boolean isTruncated() {
        return truncated;
    }

    public void setTruncated(boolean truncated) {
        this.truncated = truncated;
    }
}