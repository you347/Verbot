package com.verbot.workspace.dto.response;

import java.time.LocalDateTime;

/**
 * 工作区列表项 / 创建结果，对应 {@code java-api.yaml#WorkspaceItem}。
 *
 * <p>命名说明：Java 字段保持 camelCase，对外由 Jackson 全局 snake_case 映射
 * （user_id / is_deleted / created_at / updated_at）。</p>
 */
public class WorkspaceItem {

    private Long id;

    private Long userId;

    private String name;

    private String description;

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

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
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