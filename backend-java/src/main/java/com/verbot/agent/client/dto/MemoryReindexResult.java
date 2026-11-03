package com.verbot.agent.client.dto;

/**
 * Python 记忆索引重建响应中的 data，对应 {@code python-internal.yaml} 的重建响应。
 */
public class MemoryReindexResult {

    private long indexed;

    private long skipped;

    private String collectionName;

    private boolean degraded;

    public long getIndexed() {
        return indexed;
    }

    public void setIndexed(long indexed) {
        this.indexed = indexed;
    }

    public long getSkipped() {
        return skipped;
    }

    public void setSkipped(long skipped) {
        this.skipped = skipped;
    }

    public String getCollectionName() {
        return collectionName;
    }

    public void setCollectionName(String collectionName) {
        this.collectionName = collectionName;
    }

    public boolean isDegraded() {
        return degraded;
    }

    public void setDegraded(boolean degraded) {
        this.degraded = degraded;
    }
}
