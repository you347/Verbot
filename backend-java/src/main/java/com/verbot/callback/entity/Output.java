package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 产出文件实体，映射表 {@code outputs}。
 *
 * <p>用途：由 Python 回调（{@code POST /api/v1/callback/outputs}）写入，
 * 供产出管理（P1 不提供对外查询接口）。</p>
 *
 * <p>依据契约：{@code database/schema.sql} outputs 表。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名。</p>
 */
@TableName("outputs")
public class Output {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private Long agentId;

    private Long taskId;

    private String fileName;

    private String fileType;

    private String filePath;

    private Long fileSize;

    /**
     * 来源运行 ID（D1-2 lineage，可空）：必须属于 {@code taskId}；
     * 旧行进 NULL = 未知来源。
     */
    private String runId;

    /** 产生该产物的步骤序号（D1-2 lineage，可空；与 task_steps.step_order 同口径）。 */
    private Integer stepOrder;

    /** 产生该产物的工具（D1-2 lineage，可空；如 file_write / office_docx_write）。 */
    private String sourceTool;

    /** 云端 URL（P2 阶段启用；P1 恒为 NULL）。 */
    private String cloudUrl;

    /** 云端同步标记：true=已同步云端 false=仅本地。 */
    private Boolean isCloudSynced;

    /** 自定义标签数组，库中为 JSON 数组字符串（如 ["报告","财务"]），实体以字符串承接。 */
    private String tags;

    private Boolean isDeleted;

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

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getSourceTool() {
        return sourceTool;
    }

    public void setSourceTool(String sourceTool) {
        this.sourceTool = sourceTool;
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

    public String getTags() {
        return tags;
    }

    public void setTags(String tags) {
        this.tags = tags;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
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