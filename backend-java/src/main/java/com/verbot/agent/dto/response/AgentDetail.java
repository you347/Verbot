package com.verbot.agent.dto.response;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

/**
 * Agent 完整配置响应，对应 {@code java-api.yaml#AgentDetail}（文档 5.2）。
 *
 * <p>安全说明：本对象<b>不含</b>任何密钥明文或密文。密钥仅以别名
 * （{@code apiKeyAlias}）与掩码（{@code apiKeyMask}，来自 {@code api_keys.key_mask}）呈现。</p>
 */
public class AgentDetail {

    private Long id;

    private String name;

    private String roleDescription;

    private String systemPrompt;

    private Long apiKeyId;

    /** 绑定的模型 ID（2026-12-10 追加；NULL 表示沿用旧 api_key/model_name 口径）。 */
    private Long modelId;

    private String apiKeyAlias;

    private String apiKeyMask;

    private String modelName;

    private Integer maxTurns;

    private Integer maxContextTokens;

    /** Agent 级思考档位覆盖；NULL=跟随模型默认。 */
    private String thinkingLevel;

    /** 允许使用的 MCP 服务器 ID 列表（2026-12-11 追加）。 */
    private List<Long> mcpServerIds;

    private String avatarType;

    private String avatarColor;

    private Boolean memoryEnabled;

    private BigDecimal temperature;

    private String workspacePath;

    private String status;

    private LocalDateTime lastRunAt;

    private Boolean isDeleted;

    private LocalDateTime expireAt;

    private List<AgentToolRef> tools;

    private List<AgentSkillRef> skills;

    /** 所属工作区 ID（M1 新增，可空；契约 java-api.yaml#AgentDetail.workspace_id）。 */
    private Long workspaceId;

    /**
     * 能力契约：输入/输出 JSON Schema（M1 新增；契约 java-api.yaml#AgentDetail.capability_contract，type: object）。
     *
     * <p>以 {@code Map<String,Object>} 泛型承载，<b>不</b>建强类型 Schema 模型
     * （任务书 M1-A 已知陷阱①：勿强类型化过度）。</p>
     */
    private Map<String, Object> capabilityContract;

    /** 能力标签（M1 新增；契约 type: array/string）。 */
    private List<String> capabilityTags;

    /** 可提供的信息类型（M1 新增，用于候选筛选；契约 type: array/string）。 */
    private List<String> infoTypes;

    /** 通信权限策略（M1 新增；契约 type: object）。 */
    private Map<String, Object> commPermissions;

    private Long taskCount;

    private LocalDateTime createdAt;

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

    public String getApiKeyAlias() {
        return apiKeyAlias;
    }

    public void setApiKeyAlias(String apiKeyAlias) {
        this.apiKeyAlias = apiKeyAlias;
    }

    public String getApiKeyMask() {
        return apiKeyMask;
    }

    public void setApiKeyMask(String apiKeyMask) {
        this.apiKeyMask = apiKeyMask;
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

    public String getThinkingLevel() {
        return thinkingLevel;
    }

    public void setThinkingLevel(String thinkingLevel) {
        this.thinkingLevel = thinkingLevel;
    }

    public List<Long> getMcpServerIds() {
        return mcpServerIds;
    }

    public void setMcpServerIds(List<Long> mcpServerIds) {
        this.mcpServerIds = mcpServerIds;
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

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public LocalDateTime getLastRunAt() {
        return lastRunAt;
    }

    public void setLastRunAt(LocalDateTime lastRunAt) {
        this.lastRunAt = lastRunAt;
    }

    public Boolean getIsDeleted() {
        return isDeleted;
    }

    public void setIsDeleted(Boolean isDeleted) {
        this.isDeleted = isDeleted;
    }

    public LocalDateTime getExpireAt() {
        return expireAt;
    }

    public void setExpireAt(LocalDateTime expireAt) {
        this.expireAt = expireAt;
    }

    public List<AgentToolRef> getTools() {
        return tools;
    }

    public void setTools(List<AgentToolRef> tools) {
        this.tools = tools;
    }

    public List<AgentSkillRef> getSkills() {
        return skills;
    }

    public void setSkills(List<AgentSkillRef> skills) {
        this.skills = skills;
    }

    public Long getTaskCount() {
        return taskCount;
    }

    public void setTaskCount(Long taskCount) {
        this.taskCount = taskCount;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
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