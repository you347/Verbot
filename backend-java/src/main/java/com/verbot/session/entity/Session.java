package com.verbot.session.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 会话实体，映射表 {@code sessions}（P4.5）。
 *
 * <p>一个 Session 绑定一个 Agent 与一个工作区，包含多条顶层 Task（轮次）。
 * {@code session_id} 为主键（UUID 或迁移生成的 {@code legacy-<task_id>}），
 * 由调用方指定，故使用 {@link IdType#INPUT}。</p>
 *
 * <p>不变式（设计 §3.2）：{@code user_id / agent_id / workspace_path} 创建后不可变；
 * {@code status} 只表达 {@code active / archived}，任务运行态永远从最新 Task 读取；
 * {@code task_count} 只统计顶层 Task；删除走 {@code is_deleted} 软删。</p>
 */
@TableName("sessions")
public class Session {

    @TableId(value = "session_id", type = IdType.INPUT)
    private String sessionId;

    private Long userId;

    private Long agentId;

    /** 所属项目 ID（projects.id）；NULL=未归档。 */
    private Long projectId;

    private String workspacePath;

    /** 会话创建/迁移时继承的非主文件夹快照 JSON（LA-13；NULL=无）。 */
    private String extraWorkspacePaths;

    private String title;

    private String status;

    private Integer pinned;

    private Long lastTaskId;

    private Integer taskCount;

    private Integer messageCount;

    private LocalDateTime lastMessageAt;

    private Integer isDeleted;

    private LocalDateTime deletedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getProjectId() {
        return projectId;
    }

    public void setProjectId(Long projectId) {
        this.projectId = projectId;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getExtraWorkspacePaths() {
        return extraWorkspacePaths;
    }

    public void setExtraWorkspacePaths(String extraWorkspacePaths) {
        this.extraWorkspacePaths = extraWorkspacePaths;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getPinned() {
        return pinned;
    }

    public void setPinned(Integer pinned) {
        this.pinned = pinned;
    }

    public Long getLastTaskId() {
        return lastTaskId;
    }

    public void setLastTaskId(Long lastTaskId) {
        this.lastTaskId = lastTaskId;
    }

    public Integer getTaskCount() {
        return taskCount;
    }

    public void setTaskCount(Integer taskCount) {
        this.taskCount = taskCount;
    }

    public Integer getMessageCount() {
        return messageCount;
    }

    public void setMessageCount(Integer messageCount) {
        this.messageCount = messageCount;
    }

    public LocalDateTime getLastMessageAt() {
        return lastMessageAt;
    }

    public void setLastMessageAt(LocalDateTime lastMessageAt) {
        this.lastMessageAt = lastMessageAt;
    }

    public Integer getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Integer isDeleted) {
        this.isDeleted = isDeleted;
    }

    public LocalDateTime getDeletedAt() {
        return deletedAt;
    }

    public void setDeletedAt(LocalDateTime deletedAt) {
        this.deletedAt = deletedAt;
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