package com.verbot.agent.client.dto;

/**
 * Python 内部快照单文件变更，对应
 * {@code python-internal.yaml#InternalSnapshotFile}（Wave 2，只读）。
 */
public class PythonSnapshotFile {

    private String path;

    private String changeType;

    private boolean binary;

    private Long beforeSize;

    private Long afterSize;

    private String beforeHash;

    private String afterHash;

    private Integer additions;

    private Integer deletions;

    private String diff;

    private boolean diffTruncated;

    public String getPath() {
        return path;
    }

    public void setPath(String path) {
        this.path = path;
    }

    public String getChangeType() {
        return changeType;
    }

    public void setChangeType(String changeType) {
        this.changeType = changeType;
    }

    public boolean isBinary() {
        return binary;
    }

    public void setBinary(boolean binary) {
        this.binary = binary;
    }

    public Long getBeforeSize() {
        return beforeSize;
    }

    public void setBeforeSize(Long beforeSize) {
        this.beforeSize = beforeSize;
    }

    public Long getAfterSize() {
        return afterSize;
    }

    public void setAfterSize(Long afterSize) {
        this.afterSize = afterSize;
    }

    public String getBeforeHash() {
        return beforeHash;
    }

    public void setBeforeHash(String beforeHash) {
        this.beforeHash = beforeHash;
    }

    public String getAfterHash() {
        return afterHash;
    }

    public void setAfterHash(String afterHash) {
        this.afterHash = afterHash;
    }

    public Integer getAdditions() {
        return additions;
    }

    public void setAdditions(Integer additions) {
        this.additions = additions;
    }

    public Integer getDeletions() {
        return deletions;
    }

    public void setDeletions(Integer deletions) {
        this.deletions = deletions;
    }

    public String getDiff() {
        return diff;
    }

    public void setDiff(String diff) {
        this.diff = diff;
    }

    public boolean isDiffTruncated() {
        return diffTruncated;
    }

    public void setDiffTruncated(boolean diffTruncated) {
        this.diffTruncated = diffTruncated;
    }
}