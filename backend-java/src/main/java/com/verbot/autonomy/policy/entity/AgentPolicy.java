package com.verbot.autonomy.policy.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * Autonomy Kernel 策略实体，映射表 {@code agent_policies}（K-J2 · AA-09 数据面）。
 *
 * <p>字段与迁移脚本一致；{@code scope_type=user} 且 {@code scope_id=NULL} 表示用户作用域
 * （MySQL 唯一键不判 NULL，单行由服务层事务保证）。{@code *Json} 列以原始 JSON 文本承载。</p>
 */
@TableName("agent_policies")
public class AgentPolicy {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String scopeType;

    private Long scopeId;

    private String autonomyLevel;

    /** JSON 列原始文本（允许工具范围）。 */
    private String allowedToolsJson;

    /** JSON 列原始文本（预算策略）。 */
    private String budgetJson;

    /** JSON 列原始文本（免打扰策略）。 */
    private String dndJson;

    private Boolean enabled;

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

    public String getScopeType() {
        return scopeType;
    }

    public void setScopeType(String scopeType) {
        this.scopeType = scopeType;
    }

    public Long getScopeId() {
        return scopeId;
    }

    public void setScopeId(Long scopeId) {
        this.scopeId = scopeId;
    }

    public String getAutonomyLevel() {
        return autonomyLevel;
    }

    public void setAutonomyLevel(String autonomyLevel) {
        this.autonomyLevel = autonomyLevel;
    }

    public String getAllowedToolsJson() {
        return allowedToolsJson;
    }

    public void setAllowedToolsJson(String allowedToolsJson) {
        this.allowedToolsJson = allowedToolsJson;
    }

    public String getBudgetJson() {
        return budgetJson;
    }

    public void setBudgetJson(String budgetJson) {
        this.budgetJson = budgetJson;
    }

    public String getDndJson() {
        return dndJson;
    }

    public void setDndJson(String dndJson) {
        this.dndJson = dndJson;
    }

    public Boolean getEnabled() {
        return enabled;
    }

    public void setEnabled(Boolean enabled) {
        this.enabled = enabled;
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