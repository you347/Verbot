package com.verbot.model.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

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

    private Boolean supportsVision;

    private Boolean enableThinking;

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
