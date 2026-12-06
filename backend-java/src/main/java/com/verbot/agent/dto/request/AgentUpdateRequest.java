package com.verbot.agent.dto.request;

import jakarta.validation.constraints.Size;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 更新 Agent 请求体，对应 {@code java-api.yaml#AgentUpdateRequest}。
 *
 * <p>所有字段可选、部分更新；仅对非 null 字段生效。</p>
 */
public class AgentUpdateRequest {

    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String name;

    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String roleDescription;

    private String systemPrompt;

    private Long apiKeyId;

    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String modelName;

    private Integer maxTurns;

    private Boolean memoryEnabled;

    private BigDecimal temperature;

    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String workspacePath;

    private List<Long> toolIds;

    private List<Long> skillIds;

    /** 能力契约：输入/输出 JSON Schema（可选，object，部分更新）。 */
    private Map<String, Object> capabilityContract;

    /** 能力标签（可选，string 数组，部分更新）。 */
    private List<String> capabilityTags;

    /** 可提供的信息类型（可选，string 数组，部分更新）。 */
    private List<String> infoTypes;

    /** 通信权限策略（可选，object，部分更新）。 */
    private Map<String, Object> commPermissions;

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getRoleDescription() {
        return roleDescription;
    }

    public void setRoleDescription(String roleDescription) {
        this.roleDescription = roleDescription;
    }

    public String getSystemPrompt() {
        return systemPrompt;
    }

    public void setSystemPrompt(String systemPrompt) {
        this.systemPrompt = systemPrompt;
    }

    public Long getApiKeyId() {
        return apiKeyId;
    }

    public void setApiKeyId(Long apiKeyId) {
        this.apiKeyId = apiKeyId;
    }

    public String getModelName() {
        return modelName;
    }

    public void setModelName(String modelName) {
        this.modelName = modelName;
    }

    public Integer getMaxTurns() {
        return maxTurns;
    }

    public void setMaxTurns(Integer maxTurns) {
        this.maxTurns = maxTurns;
    }

    public Boolean getMemoryEnabled() {
        return memoryEnabled;
    }

    public void setMemoryEnabled(Boolean memoryEnabled) {
        this.memoryEnabled = memoryEnabled;
    }

    public BigDecimal getTemperature() {
        return temperature;
    }

    public void setTemperature(BigDecimal temperature) {
        this.temperature = temperature;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public List<Long> getToolIds() {
        return toolIds;
    }

    public void setToolIds(List<Long> toolIds) {
        this.toolIds = toolIds;
    }

    public List<Long> getSkillIds() {
        return skillIds;
    }

    public void setSkillIds(List<Long> skillIds) {
        this.skillIds = skillIds;
    }

    public Map<String, Object> getCapabilityContract() {
        return capabilityContract;
    }

    public void setCapabilityContract(Map<String, Object> capabilityContract) {
        this.capabilityContract = capabilityContract;
    }

    public List<String> getCapabilityTags() {
        return capabilityTags;
    }

    public void setCapabilityTags(List<String> capabilityTags) {
        this.capabilityTags = capabilityTags;
    }

    public List<String> getInfoTypes() {
        return infoTypes;
    }

    public void setInfoTypes(List<String> infoTypes) {
        this.infoTypes = infoTypes;
    }

    public Map<String, Object> getCommPermissions() {
        return commPermissions;
    }

    public void setCommPermissions(Map<String, Object> commPermissions) {
        this.commPermissions = commPermissions;
    }
}