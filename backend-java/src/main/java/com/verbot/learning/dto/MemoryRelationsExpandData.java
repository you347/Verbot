package com.verbot.learning.dto;

import java.util.List;

/**
 * 记忆关系 1 跳扩展结果（LA-13）。
 */
public class MemoryRelationsExpandData {

    private List<MemoryRelationCandidate> candidates;
    private boolean disabled;
    private String reason;

    public MemoryRelationsExpandData() {
    }

    public MemoryRelationsExpandData(List<MemoryRelationCandidate> candidates, boolean disabled, String reason) {
        this.candidates = candidates;
        this.disabled = disabled;
        this.reason = reason;
    }

    public List<MemoryRelationCandidate> getCandidates() { return candidates; }
    public void setCandidates(List<MemoryRelationCandidate> candidates) { this.candidates = candidates; }
    public boolean isDisabled() { return disabled; }
    public void setDisabled(boolean disabled) { this.disabled = disabled; }
    public String getReason() { return reason; }
    public void setReason(String reason) { this.reason = reason; }
}
