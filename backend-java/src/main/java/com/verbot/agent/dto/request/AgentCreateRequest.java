package com.verbot.agent.dto.request;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 创建 Agent 请求体，对应 {@code java-api.yaml#AgentCreateRequest}。
 *
 * <p>必填：name / roleDescription / systemPrompt / apiKeyId。</p>
 */
public class AgentCreateRequest {

    @NotBlank(message = "不能为空")
    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String name;

    @NotBlank(message = "不能为空")
    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String roleDescription;

    @NotBlank(message = "不能为空")
    private String systemPrompt;

    @NotNull(message = "不能为空")
    private Long apiKeyId;

    /** 绑定的模型 ID（可选；提供时服务端同步 api_key_id/model_name，优先于 model_name）。 */
    private Long modelId;

    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String modelName;

    private Integer maxTurns;

    /** Agent 级上下文预算（token）；0=不设预算。 */
    @Min(value = 0, message = "上下文预算不能为负数")
    @Max(value = 2_000_000, message = "上下文预算不能超过 2,000,000")
    private Integer maxContextTokens;

    /** BotAvatar 体型；空字符串=按 id/name 稳定派生。 */
    @Size(max = 20, message = "头像体型长度不能超过 20 个字符")
    private String avatarType;

    /** BotAvatar 身体颜色（#rrggbb）；空字符串=用体型自带色。 */
    @Size(max = 20, message = "头像颜色长度不能超过 20 个字符")
    private String avatarColor;

    private Boolean memoryEnabled;

    private BigDecimal temperature;

    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String workspacePath;

    private List<Long> toolIds;

    private List<Long> skillIds;

    /** 能力契约：输入/输出 JSON Schema（可选；契约 AgentDetail.capability_contract 为 object，勿强类型化）。 */
    private Map<String, Object> capabilityContract;

    /** 能力标签（可选，string 数组）。 */
    private List<String> capabilityTags;

    /** 可提供的信息类型（可选，string 数组，用于候选筛选）。 */
    private List<String> infoTypes;

    /** 通信权限策略（可选，object）。 */
    private Map<String, Object> commPermissions;

    /**
     * 所属工作区 ID（可选；{@code null} 时由服务端自动绑定当前用户的默认工作区）。
     *
     * <p>不同工作区的 Agent 之间禁止通信；工作区须属于当前用户，否则 404。</p>
     */
    private Long workspaceId;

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

    public Long getModelId() {
        return modelId;
    }

    public void setModelId(Long modelId) {
        this.modelId = modelId;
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

    public Integer getMaxContextTokens() {
        return maxContextTokens;
    }

    public void setMaxContextTokens(Integer maxContextTokens) {
        this.maxContextTokens = maxContextTokens;
    }

    public String getAvatarType() {
        return avatarType;
    }

    public void setAvatarType(String avatarType) {
        this.avatarType = avatarType;
    }

    public String getAvatarColor() {
        return avatarColor;
    }

    public void setAvatarColor(String avatarColor) {
        this.avatarColor = avatarColor;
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

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
    }
}