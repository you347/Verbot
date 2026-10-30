package com.verbot.memory.dto.response;

import java.time.LocalDateTime;

/**
 * 语义命中项，对应 {@code contracts/openapi/java-api.yaml#MemorySemanticItem}（P3 / T38）。
 *
 * <p>内容与归属以 Java 本库为准：Python 只提供 {@code memory_id} 与 {@code distance}，
 * 本类字段由 Java 回查数据库填充。</p>
 */
public class MemorySemanticItem {

    private Long id;

    private Long agentId;

    private String category;

    private String content;

    private String source;

    private LocalDateTime createdAt;

    private Double distance;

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

    public String getCategory() {
        return category;
    }

    public void setCategory(String category) {
        this.category = category;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public Double getDistance() {
        return distance;
    }

    public void setDistance(Double distance) {
        this.distance = distance;
    }
}
