package com.verbot.model.dto.response;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 模型列表/详情项，对应 {@code java-api.yaml#ModelItem}。
 *
 * <p>安全说明：只回模型元信息，不含任何密钥明文/密文；密钥仅以 {@code api_key_id} 归属呈现。</p>
 */
public class ModelItem {

    private Long id;

    private Long apiKeyId;

    private String provider;

    private String modelName;

    private String displayName;

    private String baseUrl;

    /** 模型最大上下文窗口（token）。 */
    private Integer contextWindow;

    private Boolean supportsVision;

    private Boolean enableThinking;

    /** 思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget。 */
    private String thinkingMode;

    /** 支持的思考档位（off/low/medium/high/xhigh）；空=不支持调档。 */
    private List<String> thinkingLevels;

    /** 「极高」档对应的思考 token 预算上限。 */
    private Integer thinkingBudgetMax;

    private Boolean isActive;

    private Integer sortOrder;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Long getApiKeyId() {
        return apiKeyId;
    }

    public void setApiKeyId(Long apiKeyId) {
        this.apiKeyId = apiKeyId;
    }

    public String getProvider() {
        return provider;
    }

    public void setProvider(String provider) {
        this.provider = provider;
    }

    public String getModelName() {
        return modelName;
    }

    public void setModelName(String modelName) {
        this.modelName = modelName;
    }

    public String getDisplayName() {
        return displayName;
    }

    public void setDisplayName(String displayName) {
        this.displayName = displayName;
    }

    public String getBaseUrl() {
        return baseUrl;
    }

    public void setBaseUrl(String baseUrl) {
        this.baseUrl = baseUrl;
    }

    public Integer getContextWindow() {
        return contextWindow;
    }

    public void setContextWindow(Integer contextWindow) {
        this.contextWindow = contextWindow;
    }

    public String getThinkingMode() {
        return thinkingMode;
    }

    public void setThinkingMode(String thinkingMode) {
        this.thinkingMode = thinkingMode;
    }

    public List<String> getThinkingLevels() {
        return thinkingLevels;
    }

    public void setThinkingLevels(List<String> thinkingLevels) {
        this.thinkingLevels = thinkingLevels;
    }

    public Integer getThinkingBudgetMax() {
        return thinkingBudgetMax;
    }

    public void setThinkingBudgetMax(Integer thinkingBudgetMax) {
        this.thinkingBudgetMax = thinkingBudgetMax;
    }

    public Boolean getSupportsVision() {
        return supportsVision;
    }

    public void setSupportsVision(Boolean supportsVision) {
        this.supportsVision = supportsVision;
    }

    public Boolean getEnableThinking() {
        return enableThinking;
    }

    public void setEnableThinking(Boolean enableThinking) {
        this.enableThinking = enableThinking;
    }

    public Boolean getIsActive() {
        return isActive;
    }

    public void setIsActive(Boolean isActive) {
        this.isActive = isActive;
    }

    public Integer getSortOrder() {
        return sortOrder;
    }

    public void setSortOrder(Integer sortOrder) {
        this.sortOrder = sortOrder;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
