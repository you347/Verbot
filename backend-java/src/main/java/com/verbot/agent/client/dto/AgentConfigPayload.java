package com.verbot.agent.client.dto;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

/**
 * 下发 Python 的 Agent 完整配置，对应 {@code python-internal.yaml#AgentConfig}。
 *
 * <p>字段与 {@code agent_configs} 表逐列对应；2026-12-10 起携带 Agent 绑定的模型快照
 * （{@code modelId/modelBaseUrl/modelProvider/enableThinking/supportsVision}）与
 * 派发时一次性下发的解密密钥 {@link #apiKey}（启动路径仍走
 * {@link AgentStartPayload#getApiKey()} 单列下发）。</p>
 *
 * <p>安全说明：任何情况下都不得在日志中打印本对象（尤其不含密钥，但仍遵循最小暴露原则）。</p>
 */
public class AgentConfigPayload {

    private Long id;

    private Long userId;

    private String name;

    private String roleDescription;

    private String systemPrompt;

    private Long apiKeyId;

    private String modelName;

    /**
     * 解密后的模型密钥明文（内部下发字段，2026-12-10 追加）。
     *
     * <p>安全说明：仅用于派发时一次性下发 Python；<b>禁止</b>出现在任何对外响应、
     * 日志或异常消息中。</p>
     */
    private String apiKey;

    /** 绑定的模型 ID（NULL=旧口径，Python 回落全局模型）。 */
    private Long modelId;

    /** 模型自定义 base_url（NULL=继承 API Key 的 base_url）。 */
    private String modelBaseUrl;

    /** 模型提供商（建时从 API Key 复制）。 */
    private String modelProvider;

    /** reasoning 档是否透传 thinking（NULL=回落全局设置）。 */
    private Boolean enableThinking;

    /** 是否支持图像输入（vision 档可用该模型）。 */
    private Boolean supportsVision;

    /** 模型最大上下文窗口（token）；NULL=未知（Python 回落全局默认）。 */
    private Integer modelContextWindow;

    /** 模型思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget。 */
    private String modelThinkingMode;

    /** 模型支持的思考档位 CSV（off,low,medium,high,xhigh）。 */
    private String modelThinkingLevels;

    /** 「极高」档思考 token 预算上限。 */
    private Integer modelThinkingBudgetMax;

    /** Agent 级思考档位覆盖；NULL=跟随模型默认。 */
    private String thinkingLevel;

    private Integer maxTurns;

    /** Agent 级上下文预算（token）；NULL=沿用全局压缩。 */
    private Integer maxContextTokens;

    private Boolean memoryEnabled;

    private BigDecimal temperature;

    private String workspacePath;

    /** LA-13（additive）：分组关联文件夹集合（缺省回退 [workspacePath]）。 */
    private java.util.List<String> workspacePaths;

    public java.util.List<String> getWorkspacePaths() {
        return workspacePaths;
    }

    public void setWorkspacePaths(java.util.List<String> workspacePaths) {
        this.workspacePaths = workspacePaths;
    }

    private String status;

    private LocalDateTime lastRunAt;

    private Boolean isDeleted;

    private LocalDateTime expireAt;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    private String apiKeyAlias;

    private List<ToolRefPayload> tools;

    private List<SkillRefPayload> skills;

    /**
     * 当前 Agent 可用且已启用的 MCP 服务器（2026-12-11）。
     *
     * <p>安全说明：{@code env}/{@code headers} 为解密后的明文，仅用于启动子进程/建连，
     * <b>禁止</b>写日志或出现在事件 payload 中。</p>
     */
    private List<McpServerRefPayload> mcpServers;

    /** 工作区 ID（M1 单工作区，暂可空）。 */
    private Long workspaceId;

    /**
     * 能力契约：输入/输出 JSON Schema（M1 新增）。
     *
     * <p>以<b>原始 JSON 文本</b>下发 Python：python-internal.yaml#AgentConfig 尚未展开 M1 字段，
     * Python 侧 {@code AgentConfig}（app/schemas/internal.py）以 {@code str} 承载，故此处保持
     * JSON 文本、不做强类型化（任务书 M1-A 已知陷阱①）。与 Java API 面
     * （{@code java-api.yaml#AgentDetail.capability_contract} 定义为 object）各自按其契约表达。</p>
     */
    private String capabilityContract;

    /** 能力标签（M1 新增；下发 Python 侧为原始 JSON 数组文本）。 */
    private String capabilityTags;

    /** 可提供的信息类型（M1 新增；下发 Python 侧为原始 JSON 数组文本）。 */
    private String infoTypes;

    /** 通信权限策略（M1 新增；下发 Python 侧为原始 JSON 文本）。 */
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

    public String getModelName() {
        return modelName;
    }

    public void setModelName(String modelName) {
        this.modelName = modelName;
    }

    public String getApiKey() {
        return apiKey;
    }

    public void setApiKey(String apiKey) {
        this.apiKey = apiKey;
    }

    public Long getModelId() {
        return modelId;
    }

    public void setModelId(Long modelId) {
        this.modelId = modelId;
    }

    public String getModelBaseUrl() {
        return modelBaseUrl;
    }

    public void setModelBaseUrl(String modelBaseUrl) {
        this.modelBaseUrl = modelBaseUrl;
    }

    public String getModelProvider() {
        return modelProvider;
    }

    public void setModelProvider(String modelProvider) {
        this.modelProvider = modelProvider;
    }

    public Boolean getEnableThinking() {
        return enableThinking;
    }

    public void setEnableThinking(Boolean enableThinking) {
        this.enableThinking = enableThinking;
    }

    public Boolean getSupportsVision() {
        return supportsVision;
    }

    public void setSupportsVision(Boolean supportsVision) {
        this.supportsVision = supportsVision;
    }

    public Integer getModelContextWindow() {
        return modelContextWindow;
    }

    public void setModelContextWindow(Integer modelContextWindow) {
        this.modelContextWindow = modelContextWindow;
    }

    public String getModelThinkingMode() {
        return modelThinkingMode;
    }

    public void setModelThinkingMode(String modelThinkingMode) {
        this.modelThinkingMode = modelThinkingMode;
    }

    public String getModelThinkingLevels() {
        return modelThinkingLevels;
    }

    public void setModelThinkingLevels(String modelThinkingLevels) {
        this.modelThinkingLevels = modelThinkingLevels;
    }

    public Integer getModelThinkingBudgetMax() {
        return modelThinkingBudgetMax;
    }

    public void setModelThinkingBudgetMax(Integer modelThinkingBudgetMax) {
        this.modelThinkingBudgetMax = modelThinkingBudgetMax;
    }

    public String getThinkingLevel() {
        return thinkingLevel;
    }

    public void setThinkingLevel(String thinkingLevel) {
        this.thinkingLevel = thinkingLevel;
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

    public String getApiKeyAlias() {
        return apiKeyAlias;
    }

    public void setApiKeyAlias(String apiKeyAlias) {
        this.apiKeyAlias = apiKeyAlias;
    }

    public List<ToolRefPayload> getTools() {
        return tools;
    }

    public void setTools(List<ToolRefPayload> tools) {
        this.tools = tools;
    }

    public List<SkillRefPayload> getSkills() {
        return skills;
    }

    public void setSkills(List<SkillRefPayload> skills) {
        this.skills = skills;
    }

    public List<McpServerRefPayload> getMcpServers() {
        return mcpServers;
    }

    public void setMcpServers(List<McpServerRefPayload> mcpServers) {
        this.mcpServers = mcpServers;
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