package com.verbot.output.dto.response;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 产出文件列表项（契约 java-api.yaml 第九节 outputList 响应 records 项）。
 *
 * <p>对外字段经 Jackson snake_case 映射为
 * {@code id / agent_id / task_id / file_name / file_type / file_path / file_size / tags / is_deleted / created_at}。</p>
 *
 * <p>说明：契约原列表项未列 {@code file_path} 与 {@code is_deleted}，但前端产出页与
 * 数据库事实（{@code outputs.file_path / is_deleted}）均需要，故一并返回（契约已同步补齐）。</p>
 */
public class OutputListItem {

    private Long id;

    private Long agentId;

    private Long taskId;

    private String fileName;

    private String fileType;

    private String filePath;

    private Long fileSize;

    /** 来源运行 ID（D1-2 lineage；旧行 null）。 */
    private String runId;

    /** 产生该产物的步骤序号（D1-2 lineage；旧行 null）。 */
    private Integer stepOrder;

    /** 产生该产物的工具（D1-2 lineage；旧行 null）。 */
    private String sourceTool;

    private List<String> tags;

    private Boolean isDeleted;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public List<String> getTags() {
        return tags;
    }

    public void setTags(List<String> tags) {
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
}
