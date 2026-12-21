package com.verbot.learning.dto;

/**
 * 关系扩展候选记忆（LA-13）。
 */
public class MemoryRelationCandidate {

    private String memoryType;
    private long memoryId;
    private double score;

    public MemoryRelationCandidate() {
    }

    public MemoryRelationCandidate(String memoryType, long memoryId, double score) {
        this.memoryType = memoryType;
        this.memoryId = memoryId;
        this.score = score;
    }

    public String getMemoryType() { return memoryType; }
    public void setMemoryType(String memoryType) { this.memoryType = memoryType; }
    public long getMemoryId() { return memoryId; }
    public void setMemoryId(long memoryId) { this.memoryId = memoryId; }
    public double getScore() { return score; }
    public void setScore(double score) { this.score = score; }
}
