package com.verbot.team.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 团队模板实体，映射表 {@code team_templates}（WB-19 Stage C3，additive）。
 *
 * <p>字段与 {@code database/migrations/2026-11-24_team_templates.sql} 一一对应：</p>
 * <ul>
 *   <li>{@code planJson} 是确认时的 {@code team_plan_v1} JSON 文本（MySQL JSON 列，
 *       由服务端从父任务 {@code work_reports(status='team_plan')} 快照复制并再次校验，
 *       不采信客户端提交的 plan）；</li>
 *   <li>{@code brief} 为计划 brief 的冗余展示列（加载模板时供前端预填）；</li>
 *   <li>{@code isDeleted} 软删除标记：1=已删除，不做物理删除；</li>
 *   <li>{@code useCount/lastUsedAt} 由 {@code POST /api/v1/team-templates/{id}/use}
 *       原子累加，仅用于列表展示，不参与任何执行判定。</li>
 * </ul>
 *
 * <p>owner-only：所有查询/更新都必须带 {@code user_id} 条件（Service 层保证）。</p>
 */
@TableName("team_templates")
public class TeamTemplate {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String name;

    private String description;

    private String brief;

    /** {@code team_plan_v1} JSON 文本（MySQL JSON 列）。 */
    private String planJson;

    private Long sourceTaskId;

    private Integer useCount;

    private LocalDateTime lastUsedAt;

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

    public String getBrief() {
        return brief;
    }

    public void setBrief(String brief) {
        this.brief = brief;
    }

    public String getPlanJson() {
        return planJson;
    }

    public void setPlanJson(String planJson) {
        this.planJson = planJson;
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