package com.verbot.file.dto.response;

import java.util.List;

/**
 * 目录浏览结果，对应 {@code java-api.yaml#FileBrowseData}。
 *
 * <p>语义：</p>
 * <ul>
 *   <li>{@code currentPath} 为空串 → 当前是**根列表**（Windows 盘符 / Unix {@code /}）；</li>
 *   <li>{@code parentPath} 为 {@code null} → 已无上一级可回退；</li>
 *   <li>{@code truncated} 为真 → 单层条目超出上限（500），只返回前 500 条。</li>
 * </ul>
 */
public class FileBrowseData {

    /** 当前浏览的目录绝对路径；根列表场景为空串。 */
    private String currentPath;

    /** 上一级目录绝对路径；已在根或当前为根列表时为 null。 */
    private String parentPath;

    /** 子目录列表。 */
    private List<FileBrowseEntry> entries;

    /** 是否因超出单层上限被截断。 */
    private Boolean truncated;

    public FileBrowseData() {
    }

    public FileBrowseData(String currentPath, String parentPath,
                          List<FileBrowseEntry> entries, Boolean truncated) {
        this.currentPath = currentPath;
        this.parentPath = parentPath;
        this.entries = entries;
        this.truncated = truncated;
    }

    public String getCurrentPath() {
        return currentPath;
    }

    public void setCurrentPath(String currentPath) {
        this.currentPath = currentPath;
    }

    public String getParentPath() {
        return parentPath;
    }

    public void setParentPath(String parentPath) {
        this.parentPath = parentPath;
    }

    public List<FileBrowseEntry> getEntries() {
        return entries;
    }

    public void setEntries(List<FileBrowseEntry> entries) {
        this.entries = entries;
    }

    public Boolean getTruncated() {
        return truncated;
    }

    public void setTruncated(Boolean truncated) {
        this.truncated = truncated;
    }
}
