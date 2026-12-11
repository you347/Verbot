package com.verbot.model.dto.request;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 添加模型请求体，对应 {@code java-api.yaml#ModelCreateRequest}。
 *
 * <p>{@code provider} 由服务端从归属 API Key 复制，不接受客户端传值；
 * {@code api_key_id} 与 {@code model_name} 建后不可改。</p>
 */
public class ModelCreateRequest {

    @NotNull(message = "不能为空")
    private Long apiKeyId;

    @NotBlank(message = "不能为空")
    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String modelName;

    @NotBlank(message = "不能为空")
    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String displayName;

    @Size(max = 200, message = "长度不能超过 200 个字符")
    private String baseUrl;

    /** 模型最大上下文窗口（token）；缺省 128000。 */
    @Min(value = 1000, message = "上下文窗口不能小于 1000")
    @Max(value = 4000000, message = "上下文窗口不能大于 4000000")
    private Integer contextWindow;

    private Boolean supportsVision;

    private Boolean enableThinking;

    /** 思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget。 */
    private String thinkingMode;

    /** 支持的思考档位：off/low/medium/high/xhigh。 */
    private List<String> thinkingLevels;

    /** 「极高」档思考 token 预算上限。 */
    @Min(value = 0, message = "思考预算不能为负")
    @Max(value = 200000, message = "思考预算不能大于 200000")
    private Integer thinkingBudgetMax;

    private Boolean isActive;

    private Integer sortOrder;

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
}
