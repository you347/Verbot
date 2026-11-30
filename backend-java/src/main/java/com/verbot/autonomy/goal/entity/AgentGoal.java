package com.verbot.autonomy.goal.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * Autonomy Kernel 持久目标实体，映射表 {@code agent_goals}（K-J1 · AA-07）。
 *
 * <p>字段与迁移脚本 {@code database/migrations/2026-11-28_autonomy_kernel.sql} 一致；
 * {@code status} 为 {@code active/paused/achieved/abandoned}，{@code version} 供乐观锁。
 * {@code budget_json} 以<b>原始 JSON 文本</b>承载（与 Agent 实体对 JSON 列的处理一致），
 * 由服务层负责序列化/解析。</p>
 *
 * <p>归属只由服务层从 JWT 解析的 {@code userId} 写入；实体本身不感知当前用户。</p>
 */
@TableName("agent_goals")
public class AgentGoal {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private Long agentId;

    private String title;

    private String objective;

    private String successCriteria;

    private String status;

    /** 暂停来源（user/pause_all）；仅 status=paused 时有意义。 */
    private String pausedBy;

    private Integer priority;

    private String autonomyLevel;

    /** JSON 列原始文本（{token/费用/时长/工具次数/并发} 快照）。 */
    private String budgetJson;

    private LocalDateTime nextActionAt;

    private LocalDateTime expiresAt;

    private Long currentTaskId;

    /** K2-LOOP 原始 JSON 状态；由 GoalLoopCoordinator 单写。 */
    private String loopStateJson;

    private Integer version;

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

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getObjective() {
        return objective;
    }

    public void setObjective(String objective) {
        this.objective = objective;
    }

    public String getSuccessCriteria() {
        return successCriteria;
    }

    public void setSuccessCriteria(String successCriteria) {
        this.successCriteria = successCriteria;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getPausedBy() {
        return pausedBy;
    }

    public void setPausedBy(String pausedBy) {
        this.pausedBy = pausedBy;
    }

    public Integer getPriority() {
        return priority;
    }

    public void setPriority(Integer priority) {
        this.priority = priority;
    }

    public String getAutonomyLevel() {
        return autonomyLevel;
    }

    public void setAutonomyLevel(String autonomyLevel) {
        this.autonomyLevel = autonomyLevel;
    }

    public String getBudgetJson() {
        return budgetJson;
    }

    public void setBudgetJson(String budgetJson) {
        this.budgetJson = budgetJson;
    }

    public LocalDateTime getNextActionAt() {
        return nextActionAt;
    }

    public void setNextActionAt(LocalDateTime nextActionAt) {
        this.nextActionAt = nextActionAt;
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
    }

    public Long getCurrentTaskId() {
        return currentTaskId;
    }

    public void setCurrentTaskId(Long currentTaskId) {
        this.currentTaskId = currentTaskId;
    }

    public String getLoopStateJson() {
        return loopStateJson;
    }

    public void setLoopStateJson(String loopStateJson) {
        this.loopStateJson = loopStateJson;
    }

    public Integer getVersion() {
        return version;
    }

    public void setVersion(Integer version) {
        this.version = version;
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