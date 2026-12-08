package com.verbot.task.dto.response;

/**
 * checkpoint 内各变更类型的文件数，对应 {@code java-api.yaml#ChangeCounts}（Wave 2，只读）。
 *
 * <p>计数来自 Python SnapshotManager 的真实统计，Java 不做推算。</p>
 */
public class ChangeCountsData {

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