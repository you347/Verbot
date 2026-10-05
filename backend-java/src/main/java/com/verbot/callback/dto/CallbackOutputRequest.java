package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/**
 * 回调产出文件请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/outputs}，Python 生成产出文件时回调，
 * 由 Java 写入 {@code outputs} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackOutputRequest}（文档 9.3 / 第十五节表 24）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code file_name} / {@code file_size} 等）。</p>
 */
public class CallbackOutputRequest {

    /** 用户 ID。 */
    @NotNull(message = "不能为空")
    private Long userId;

    /** 来源 Agent ID。 */
    @NotNull(message = "不能为空")
    private Long agentId;

    /** 来源任务 ID（可为空）。 */
    private Long taskId;

    /** 文件名。 */
    @NotBlank(message = "不能为空")
    private String fileName;

    /** 文件类型：pdf/word/excel/txt/md/csv/json/image。 */
    @NotBlank(message = "不能为空")
    private String fileType;

    /** 本地存储路径。 */
    @NotBlank(message = "不能为空")
    private String filePath;

    /** 文件大小（字节）。 */
    private Long fileSize;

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
}