package com.verbot.task.dto.response;

import java.util.List;

/**
 * 任务变更证据摘要，对应 {@code java-api.yaml#TaskChangesSummary}（Wave 2，只读）。
 *
 * <p>数据源优先级：AG-4 快照 checkpoint &gt; {@code task_steps} 写工具触碰文件。
 * 快照不可用时降级为触碰文件（无 Diff），不会伪装成“没有变更”。</p>
 */
public class TaskChangesSummaryData {

    private Long taskId;

    /** 是否存在任何变更证据（快照或触碰文件）。 */
    private boolean available;

    /** 是否可读取内容 Diff；steps 降级时为 false。 */
    private boolean diffAvailable;

    /** snapshot / steps / none。 */
    private String source;

    /** AG-4 快照是否启用（ag_snapshot_enabled）。 */
    private boolean snapshotEnabled;

    /** snapshot_disabled / no_checkpoint / no_write_steps；可为 null。 */
    private String reasonCode;

    private List<ChangeCheckpointData> checkpoints;

    private List<TouchedFileData> touchedFiles;

    private boolean truncated;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public boolean isAvailable() {
        return available;
    }

    public void setAvailable(boolean available) {
        this.available = available;
    }

    public boolean isDiffAvailable() {
        return diffAvailable;
    }

    public void setDiffAvailable(boolean diffAvailable) {
        this.diffAvailable = diffAvailable;
    }

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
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

    public List<ChangeCheckpointData> getCheckpoints() {
        return checkpoints;
    }

    public void setCheckpoints(List<ChangeCheckpointData> checkpoints) {
        this.checkpoints = checkpoints;
    }

    public List<TouchedFileData> getTouchedFiles() {
        return touchedFiles;
    }

    public void setTouchedFiles(List<TouchedFileData> touchedFiles) {
        this.touchedFiles = touchedFiles;
    }

    public boolean isTruncated() {
        return truncated;
    }

    public void setTruncated(boolean truncated) {
        this.truncated = truncated;
    }
}