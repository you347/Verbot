package com.verbot.team.dto.response;

import com.verbot.task.dto.TeamPlanV1;

import java.time.LocalDateTime;

/**
 * 团队模板详情（WB-19，{@code GET /api/v1/team-templates/{id}} 与写接口响应）。
 *
 * <p>{@code plan} 为 {@code plan_json} 解析后的 {@code team_plan_v1}，供前端预览/预填；
 * 前端加载模板后仍走既有 {@code POST /tasks/{task_id}/team-plan/confirm}，本服务不执行。</p>
 */
public class TeamTemplateDetail {

    private Long id;

    private String name;

    private String description;

    private String brief;

    private Long sourceTaskId;

    private Integer useCount;

    private LocalDateTime lastUsedAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    private TeamPlanV1 plan;

    public TeamTemplateDetail() {
    }

    public TeamTemplateDetail(Long id, String name, String description, String brief,
                              Long sourceTaskId, Integer useCount, LocalDateTime lastUsedAt,
                              LocalDateTime createdAt, LocalDateTime updatedAt, TeamPlanV1 plan) {
        this.id = id;
        this.name = name;
        this.description = description;
        this.brief = brief;
        this.sourceTaskId = sourceTaskId;
        this.useCount = useCount;
        this.lastUsedAt = lastUsedAt;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
        this.plan = plan;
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

    public TeamPlanV1 getPlan() {
        return plan;
    }

    public void setPlan(TeamPlanV1 plan) {
        this.plan = plan;
    }
}