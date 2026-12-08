package com.verbot.agent.client.dto;

/**
 * Python 内部快照计数，对应 {@code python-internal.yaml#InternalSnapshotCounts}。
 */
public class PythonSnapshotCounts {

    private Integer added;

    private Integer modified;

    private Integer deleted;

    private Integer unchanged;

    public Integer getAdded() {
        return added;
    }

    public void setAdded(Integer added) {
        this.added = added;
    }

    public Integer getModified() {
        return modified;
    }

    public void setModified(Integer modified) {
        this.modified = modified;
    }

    public Integer getDeleted() {
        return deleted;
    }

    public void setDeleted(Integer deleted) {
        this.deleted = deleted;
    }

    public Integer getUnchanged() {
        return unchanged;
    }

    public void setUnchanged(Integer unchanged) {
        this.unchanged = unchanged;
    }
}