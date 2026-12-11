package com.verbot.agent.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.math.BigDecimal;
import java.time.LocalDateTime;

/**
 * Agent 配置实体，映射表 {@code agent_configs}。
 *
 * <p>依据契约：{@code database/schema.sql} agent_configs 表、
 * {@code contracts/openapi/python-internal.yaml#AgentConfig}。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名。</p>
 *
 * <p>状态说明：{@code status} 为持久化启停状态（仅启停时由本模块写入）；
 * 实时状态在 Redis（{@code agent:status:{user_id}:{agent_id}}），本实体不承载。</p>
 */
@TableName("agent_configs")
public class Agent {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private String name;

    private String roleDescription;

    private String systemPrompt;

    private Long apiKeyId;

    /** 绑定的模型 ID（对应列 agent_configs.model_id；NULL=沿用旧 api_key/model_name 口径）。 */
    private Long modelId;

    private String modelName;

    private Integer maxTurns;

    private Integer maxContextTokens;

    /** Agent 级思考档位覆盖（off/low/medium/high/xhigh）；NULL=跟随模型默认。 */
    private String thinkingLevel;

    private String avatarType;

    private String avatarColor;

    private Boolean memoryEnabled;

    private BigDecimal temperature;

    private String workspacePath;

    private String status;

    private LocalDateTime lastRunAt;

    private Boolean isDeleted;

    private LocalDateTime expireAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    /** 工作区 ID（M1 单工作区，暂可空；对应列 agent_configs.workspace_id）。 */
    private Long workspaceId;

    /**
     * 能力契约：输入/输出 JSON Schema（对应列 agent_configs.capability_contract）。
     *
     * <p>刻意以 {@code String} 承载<b>原始 JSON 文本</b>，不建强类型模型
     * （任务书 M1-A 已知陷阱①：能力契约是 JSON Schema 字符串，勿强类型化过度）。</p>
     */
    private String capabilityContract;

    /** 能力标签数组（对应列 agent_configs.capability_tags，原始 JSON 数组文本）。 */
    private String capabilityTags;

    /** 可提供的信息类型数组（对应列 agent_configs.info_types，原始 JSON 数组文本，用于候选筛选）。 */
    private String infoTypes;

    /** 通信权限策略（对应列 agent_configs.comm_permissions，原始 JSON 文本）。 */
    private String commPermissions;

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

    public String getThinkingLevel() {
        return thinkingLevel;
    }

    public void setThinkingLevel(String thinkingLevel) {
        this.thinkingLevel = thinkingLevel;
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

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
    }

    public String getCapabilityContract() {
        return capabilityContract;
    }

    public void setCapabilityContract(String capabilityContract) {
        this.capabilityContract = capabilityContract;
    }

    public String getCapabilityTags() {
        return capabilityTags;
    }

    public void setCapabilityTags(String capabilityTags) {
        this.capabilityTags = capabilityTags;
    }

    public String getInfoTypes() {
        return infoTypes;
    }

    public void setInfoTypes(String infoTypes) {
        this.infoTypes = infoTypes;
    }

    public String getCommPermissions() {
        return commPermissions;
    }

    public void setCommPermissions(String commPermissions) {
        this.commPermissions = commPermissions;
    }
}