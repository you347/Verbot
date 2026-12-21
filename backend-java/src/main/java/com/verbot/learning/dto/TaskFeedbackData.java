package com.verbot.learning.dto;

/**
 * 任务显式评价结果（LA-11 / D1，POST /api/v1/tasks/{task_id}/feedback 的 data）。
 */
public class TaskFeedbackData {

    private Long taskId;
    private String signal;
    private int applied;
    private int privateCount;
    private int sharedCount;
    private boolean duplicate;
    private boolean disabled;
    private boolean noRecall;

    public Long getTaskId() { return taskId; }
    public void setTaskId(Long taskId) { this.taskId = taskId; }
    public String getSignal() { return signal; }
    public void setSignal(String signal) { this.signal = signal; }
    public int getApplied() { return applied; }
    public void setApplied(int applied) { this.applied = applied; }
    public int getPrivateCount() { return privateCount; }
    public void setPrivateCount(int privateCount) { this.privateCount = privateCount; }
    public int getSharedCount() { return sharedCount; }
    public void setSharedCount(int sharedCount) { this.sharedCount = sharedCount; }
    public boolean isDuplicate() { return duplicate; }
    public void setDuplicate(boolean duplicate) { this.duplicate = duplicate; }
    public boolean isDisabled() { return disabled; }
    public void setDisabled(boolean disabled) { this.disabled = disabled; }
    public boolean isNoRecall() { return noRecall; }
    public void setNoRecall(boolean noRecall) { this.noRecall = noRecall; }
}
