package com.verbot.search.dto.response;

import java.time.LocalDateTime;

/**
 * 全局搜索命中产出项，对应 {@code contracts/openapi/java-api.yaml#SearchData.outputs} 项。
 */
public class SearchOutputItem {

    private Long id;

    private String fileName;

    private String fileType;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
