package com.verbot.output.dto.response;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 产出文件详情（契约 java-api.yaml outputGetDetail 响应 data）。
 *
 * <p>对外字段经 Jackson snake_case 映射为
 * {@code id / user_id / agent_id / task_id / file_name / file_type / file_path / file_size /
 * cloud_url / is_cloud_synced / tags / created_at / updated_at}。</p>
 */
public class OutputDetail {

    private Long id;

    private Long userId;

    private Long agentId;

    private Long taskId;

    private String fileName;

    private String fileType;

    private String filePath;

    private Long fileSize;

    private String cloudUrl;

    private Boolean isCloudSynced;

    private List<String> tags;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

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

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getFileName() {
        return fileName;
    }

    public void setFileName(String fileName) {
        this.fileName = fileName;
    }

    public String getFileType() {
        return fileType;
    }

    public void setFileType(String fileType) {
        this.fileType = fileType;
    }

    public String getFilePath() {
        return filePath;
    }

    public void setFilePath(String filePath) {
        this.filePath = filePath;
    }

    public Long getFileSize() {
        return fileSize;
    }

    public void setFileSize(Long fileSize) {
        this.fileSize = fileSize;
    }

    public String getCloudUrl() {
        return cloudUrl;
    }

    public void setCloudUrl(String cloudUrl) {
        this.cloudUrl = cloudUrl;
    }

    public Boolean getIsCloudSynced() {
        return isCloudSynced;
    }

    public void setIsCloudSynced(Boolean isCloudSynced) {
        this.isCloudSynced = isCloudSynced;
    }

    public List<String> getTags() {
        return tags;
    }

    public void setTags(List<String> tags) {
        this.tags = tags;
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
