package com.verbot.task.dto.response;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 单个 checkpoint 的变更文件与聚合 Diff，对应 {@code java-api.yaml#TaskChangeSet}
 * （Wave 2，只读）。
 *
 * <p>不返回宿主绝对路径、{@code workspace_path} 或 blob 存储路径。</p>
 */
public class TaskChangeSetData {

    private Long taskId;

    private String checkpointId;

    private String turnId;

    private LocalDateTime createdAt;

    private List<ChangeFileData> files;

    /** 聚合 unified diff；可能被 max_chars 截断。 */
    private String diff;

    private boolean truncated;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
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

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public List<ChangeFileData> getFiles() {
        return files;
    }

    public void setFiles(List<ChangeFileData> files) {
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