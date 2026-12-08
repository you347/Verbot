package com.verbot.task.dto.response;

/**
 * 单文件变更与 Diff，对应 {@code java-api.yaml#ChangeFile}（Wave 2，只读）。
 *
 * <p>文本文件返回 unified diff；二进制文件 {@code binary=true}，只返回摘要行
 * （{@code additions/deletions=0}）。{@code beforeHash/afterHash} 可能为 null。</p>
 */
public class ChangeFileData {

    /** 相对工作区、POSIX 风格路径。 */
    private String path;

    /** added / modified / deleted。 */
    private String changeType;

    private boolean binary;

    private Long beforeSize;

    private Long afterSize;

    private String beforeHash;

    private String afterHash;

    private Integer additions;

    private Integer deletions;

    /** unified diff；binary=true 时为摘要行。 */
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