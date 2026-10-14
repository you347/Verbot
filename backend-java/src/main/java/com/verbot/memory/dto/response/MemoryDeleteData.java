package com.verbot.memory.dto.response;

/**
 * 删除记忆响应 data（契约 java-api.yaml memoryDeleteGlobal / memoryDeleteAgentPrivate）：{@code id / is_deleted}。
 */
public class MemoryDeleteData {

    private Long id;

    private Boolean isDeleted;

    public MemoryDeleteData() {
    }

    public MemoryDeleteData(Long id, Boolean isDeleted) {
        this.id = id;
        this.isDeleted = isDeleted;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }
}
