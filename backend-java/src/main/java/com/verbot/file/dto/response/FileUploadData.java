package com.verbot.file.dto.response;

/**
 * 文件上传结果，对应 {@code java-api.yaml#FileUploadData}。
 *
 * <p>命名说明：Java 字段保持 camelCase，对外由 Jackson 全局 snake_case 映射
 * （file_id / file_name / file_path / file_size / mime_type）。</p>
 */
public class FileUploadData {

    /** 上传文件ID（uploaded_files.id）。 */
    private Long fileId;

    /** 原始文件名（展示用）。 */
    private String fileName;

    /** 服务端绝对路径（供 attachments(type=file).path 引用）。 */
    private String filePath;

    /** 文件大小（字节）。 */
    private Long fileSize;

    /** MIME 类型；未知时为 null（Jackson non_null 不输出）。 */
    private String mimeType;

    public Long getFileId() {
        return fileId;
    }

    public void setFileId(Long fileId) {
        this.fileId = fileId;
    }

    public String getFileName() {
        return fileName;
    }

    public void setFileName(String fileName) {
        this.fileName = fileName;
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

    public String getMimeType() {
        return mimeType;
    }

    public void setMimeType(String mimeType) {
        this.mimeType = mimeType;
    }
}