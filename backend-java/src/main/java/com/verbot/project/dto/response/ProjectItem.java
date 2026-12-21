package com.verbot.project.dto.response;

import com.verbot.project.dto.ProjectFolder;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 项目列表/详情项，对应 {@code java-api.yaml#ProjectItem}。
 */
public class ProjectItem {

    private Long id;

    private String name;

    private String workspacePath;

    /** LA-13：关联文件夹集合（旧项目 folders=NULL 时返回 [{workspace_path, primary:true}]）。 */
    private List<ProjectFolder> folders;

    /** LA-13：文件夹集合版本。 */
    private Integer foldersVersion;

    public List<ProjectFolder> getFolders() {
        return folders;
    }

    public void setFolders(List<ProjectFolder> folders) {
        this.folders = folders;
    }

    public Integer getFoldersVersion() {
        return foldersVersion;
    }

    public void setFoldersVersion(Integer foldersVersion) {
        this.foldersVersion = foldersVersion;
    }

    private Boolean pinned;

    private Boolean archived;

    private Boolean isInbox;

    private Integer sessionCount;

    private LocalDateTime lastMessageAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public Boolean getPinned() {
        return pinned;
    }

    public void setPinned(Boolean pinned) {
        this.pinned = pinned;
    }

    public Boolean getArchived() {
        return archived;
    }

    public void setArchived(Boolean archived) {
        this.archived = archived;
    }

    public Boolean getIsInbox() {
        return isInbox;
    }

    public void setIsInbox(Boolean isInbox) {
        this.isInbox = isInbox;
    }

    public Integer getSessionCount() {
        return sessionCount;
    }

    public void setSessionCount(Integer sessionCount) {
        this.sessionCount = sessionCount;
    }

    public LocalDateTime getLastMessageAt() {
        return lastMessageAt;
    }

    public void setLastMessageAt(LocalDateTime lastMessageAt) {
        this.lastMessageAt = lastMessageAt;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}
