package com.verbot.agent.client.dto;

/** 下发 Python 的原子工具引用。 */
public class ToolRefPayload {
    private Long id;
    private String toolCode;
    private String name;
    private String riskLevel;

    public ToolRefPayload() {
    }

    public ToolRefPayload(Long id, String toolCode, String name, String riskLevel) {
        this.id = id;
        this.toolCode = toolCode;
        this.name = name;
        this.riskLevel = riskLevel;
    }

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }
    public String getToolCode() { return toolCode; }
    public void setToolCode(String toolCode) { this.toolCode = toolCode; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getRiskLevel() { return riskLevel; }
    public void setRiskLevel(String riskLevel) { this.riskLevel = riskLevel; }
}
