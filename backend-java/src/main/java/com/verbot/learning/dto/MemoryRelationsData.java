package com.verbot.learning.dto;

/**
 * 记忆关系写入结果（LA-13 可选图谱）。
 */
public class MemoryRelationsData {

    private int applied;
    private int skipped;
    private boolean disabled;
    private String reason;

    public MemoryRelationsData() {
    }

    public MemoryRelationsData(int applied, int skipped, boolean disabled, String reason) {
        this.applied = applied;
        this.skipped = skipped;
        this.disabled = disabled;
        this.reason = reason;
    }

    public int getApplied() { return applied; }
    public void setApplied(int applied) { this.applied = applied; }
    public int getSkipped() { return skipped; }
    public void setSkipped(int skipped) { this.skipped = skipped; }
    public boolean isDisabled() { return disabled; }
    public void setDisabled(boolean disabled) { this.disabled = disabled; }
    public String getReason() { return reason; }
    public void setReason(String reason) { this.reason = reason; }
}
