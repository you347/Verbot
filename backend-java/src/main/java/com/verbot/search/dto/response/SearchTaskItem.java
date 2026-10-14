package com.verbot.search.dto.response;

import java.time.LocalDateTime;

/**
 * 全局搜索命中任务项，对应 {@code contracts/openapi/java-api.yaml#SearchData.tasks} 项。
 */
public class SearchTaskItem {

    private Long id;

    private String title;

    private String status;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
