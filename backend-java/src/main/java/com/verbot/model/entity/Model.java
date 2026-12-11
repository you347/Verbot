package com.verbot.model.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 用户添加的模型实体，映射表 {@code models}。
 *
 * <p>与 {@code api_keys} 解耦：一把 Key 可挂多个模型，模型独立启停；
 * {@code api_key_id} 建后不可改。{@code base_url} 为空表示继承所属 API Key。</p>
 */
@TableName("models")
public class Model {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long userId;

    private Long apiKeyId;

    private String provider;

    private String modelName;

    private String displayName;

    private String baseUrl;

    /** 模型最大上下文窗口（token）；会话上下文滑杆上限以此为准。 */
    private Integer contextWindow;

    private Boolean supportsVision;

    private Boolean enableThinking;

    /** 思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget。 */
    private String thinkingMode;

    /** 支持的思考档位 CSV（off,low,medium,high,xhigh）；空=不支持调档。 */
    private String thinkingLevels;

    /** 「极高」档对应的思考 token 预算上限；NULL=按厂商默认。 */
    private Integer thinkingBudgetMax;

    private Boolean isActive;

    private Integer sortOrder;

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

    public String getThinkingMode() {
        return thinkingMode;
    }

    public void setThinkingMode(String thinkingMode) {
        this.thinkingMode = thinkingMode;
    }

    public String getThinkingLevels() {
        return thinkingLevels;
    }

    public void setThinkingLevels(String thinkingLevels) {
        this.thinkingLevels = thinkingLevels;
    }

    public Integer getThinkingBudgetMax() {
        return thinkingBudgetMax;
    }

    public void setThinkingBudgetMax(Integer thinkingBudgetMax) {
        this.thinkingBudgetMax = thinkingBudgetMax;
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

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}
