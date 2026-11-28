package com.verbot.autonomy.policy.dto;

import jakarta.validation.constraints.Min;

import java.util.Map;

/**
 * 新建/整体替换 user 作用域策略（{@code AutonomyPolicyPutRequest}）。
 *
 * <p>PUT 语义：缺省字段按默认值回填（{@code autonomy_level=L2}、{@code enabled=true}、
 * DND 22:00–08:00），JSON 列为 null 表示「按默认策略」。{@code version} 可选：
 * 0/缺省不校验，≥1 时做乐观锁。</p>
 */
public class AutonomyPolicyPutRequest {

    private String autonomyLevel;

    private Map<String, Object> allowedToolsJson;

    private Map<String, Object> budgetJson;

    private Map<String, Object> dndJson;

    private Boolean enabled;

    @Min(value = 0, message = "version 必须 ≥ 0")
    private Integer version;

    public String getAutonomyLevel() {
        return autonomyLevel;
    }

    public void setAutonomyLevel(String autonomyLevel) {
        this.autonomyLevel = autonomyLevel;
    }

    public Map<String, Object> getAllowedToolsJson() {
        return allowedToolsJson;
    }

    public void setAllowedToolsJson(Map<String, Object> allowedToolsJson) {
        this.allowedToolsJson = allowedToolsJson;
    }

    public Map<String, Object> getBudgetJson() {
        return budgetJson;
    }

    public void setBudgetJson(Map<String, Object> budgetJson) {
        this.budgetJson = budgetJson;
    }

    public Map<String, Object> getDndJson() {
        return dndJson;
    }

    public void setDndJson(Map<String, Object> dndJson) {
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
}