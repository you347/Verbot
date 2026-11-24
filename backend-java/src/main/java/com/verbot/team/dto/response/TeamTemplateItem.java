package com.verbot.team.dto.response;

import java.time.LocalDateTime;

/**
 * 团队模板列表项（WB-19，{@code GET /api/v1/team-templates}）。
 *
 * <p>不含 plan（列表只展示名称/描述/来源任务/使用次数/最近使用时间）；
 * 计划通过详情端点读取，供前端预览后复用既有 confirm。</p>
 */
public class TeamTemplateItem {

    private Long id;

    private String name;

    private String description;

    private String brief;

    private Long sourceTaskId;

    private Integer useCount;

    private LocalDateTime lastUsedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public TeamTemplateItem() {
    }

    public TeamTemplateItem(Long id, String name, String description, String brief,
                            Long sourceTaskId, Integer useCount, LocalDateTime lastUsedAt,
                            LocalDateTime createdAt, LocalDateTime updatedAt) {
        this.id = id;
        this.name = name;
        this.description = description;
        this.brief = brief;
        this.sourceTaskId = sourceTaskId;
        this.useCount = useCount;
        this.lastUsedAt = lastUsedAt;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public String getBrief() {
        return brief;
    }

    public void setBrief(String brief) {
        this.brief = brief;
    }

    public Long getSourceTaskId() {
        return sourceTaskId;
    }

    public void setSourceTaskId(Long sourceTaskId) {
        this.sourceTaskId = sourceTaskId;
    }

    public Integer getUseCount() {
        return useCount;
    }

    public void setUseCount(Integer useCount) {
        this.useCount = useCount;
    }

    public LocalDateTime getLastUsedAt() {
        return lastUsedAt;
    }

    public void setLastUsedAt(LocalDateTime lastUsedAt) {
        this.lastUsedAt = lastUsedAt;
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