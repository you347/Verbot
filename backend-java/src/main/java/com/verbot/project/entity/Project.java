package com.verbot.project.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 项目实体，映射表 {@code projects}（2026-12-11）。
 *
 * <p>项目 = 本地文件夹工作区；会话通过 {@code sessions.project_id} 挂在项目下。
 * 每个用户有一个 {@code is_inbox=1} 的「未归档」系统项目，承接无项目归属的历史会话，
 * 不能新建任务、不能删除。</p>
 */
@TableName("projects")
public class Project {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String name;

    /** 项目工作区（容器路径）；未归档项目为空串；镜像 folders 中的主文件夹。 */
    private String workspacePath;

    /** 关联文件夹集合 JSON 文本（LA-13；NULL=旧数据按 workspace_path 视为唯一主文件夹）。 */
    private String folders;

    /** 文件夹集合版本；每次变更 +1（LA-13 审计）。 */
    private Integer foldersVersion;

    private Integer pinned;

    private Integer archived;

    private Integer sortOrder;

    private Integer isInbox;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    private LocalDateTime deletedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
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

    public String getFolders() {
        return folders;
    }

    public void setFolders(String folders) {
        this.folders = folders;
    }

    public Integer getFoldersVersion() {
        return foldersVersion;
    }

    public void setFoldersVersion(Integer foldersVersion) {
        this.foldersVersion = foldersVersion;
    }

    public Integer getPinned() {
        return pinned;
    }

    public void setPinned(Integer pinned) {
        this.pinned = pinned;
    }

    public Integer getArchived() {
        return archived;
    }

    public void setArchived(Integer archived) {
        this.archived = archived;
    }

    public Integer getSortOrder() {
        return sortOrder;
    }

    public void setSortOrder(Integer sortOrder) {
        this.sortOrder = sortOrder;
    }

    public Integer getIsInbox() {
        return isInbox;
    }

    public void setIsInbox(Integer isInbox) {
        this.isInbox = isInbox;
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

    public LocalDateTime getDeletedAt() {
        return deletedAt;
    }

    public void setDeletedAt(LocalDateTime deletedAt) {
        this.deletedAt = deletedAt;
    }
}
