package com.verbot.learning.dto;

/**
 * Reflect next_actions 提案回调结果（LA-14）。
 */
public class ReflectProposalsData {

    private int created;
    private int skipped;
    private boolean disabled;
    private String reason;

    public ReflectProposalsData() {
    }

    public ReflectProposalsData(int created, int skipped, boolean disabled, String reason) {
        this.created = created;
        this.skipped = skipped;
        this.disabled = disabled;
        this.reason = reason;
    }

    public int getCreated() { return created; }
    public void setCreated(int created) { this.created = created; }
    public int getSkipped() { return skipped; }
    public void setSkipped(int skipped) { this.skipped = skipped; }
    public boolean isDisabled() { return disabled; }
    public void setDisabled(boolean disabled) { this.disabled = disabled; }
    public String getReason() { return reason; }
    public void setReason(String reason) { this.reason = reason; }
}
