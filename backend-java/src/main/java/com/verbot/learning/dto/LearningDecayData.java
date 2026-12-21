package com.verbot.learning.dto;

/**
 * Python 私有记忆效用衰减结果（LA-15）。
 */
public class LearningDecayData {

    private long scanned;
    private long updated;
    private long skipped;

    public long getScanned() { return scanned; }
    public void setScanned(long scanned) { this.scanned = scanned; }
    public long getUpdated() { return updated; }
    public void setUpdated(long updated) { this.updated = updated; }
    public long getSkipped() { return skipped; }
    public void setSkipped(long skipped) { this.skipped = skipped; }
}
