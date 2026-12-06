package com.verbot.tool.dto.response;

import java.util.Map;

/** 原子工具详情；parameters 为参数名 -> 类型字符串。 */
public class ToolDetail {
    private Long id;
    private String toolCode;
    private String name;
    private String description;
    private Map<String, String> parameters;
    private String riskLevel;
    private String phase;
    private Boolean isActive;

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }
    public String getToolCode() { return toolCode; }
    public void setToolCode(String toolCode) { this.toolCode = toolCode; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }
    public Map<String, String> getParameters() { return parameters; }
    public void setParameters(Map<String, String> parameters) { this.parameters = parameters; }
    public String getRiskLevel() { return riskLevel; }
    public void setRiskLevel(String riskLevel) { this.riskLevel = riskLevel; }
    public String getPhase() { return phase; }
    public void setPhase(String phase) { this.phase = phase; }
    public Boolean getIsActive() { return isActive; }
    public void setIsActive(Boolean isActive) { this.isActive = isActive; }
}
