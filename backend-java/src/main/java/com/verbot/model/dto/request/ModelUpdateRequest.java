package com.verbot.model.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 更新模型请求体，对应 {@code java-api.yaml#ModelUpdateRequest}。
 *
 * <p>所有字段可选、部分更新；不支持修改 {@code api_key_id} 与 {@code model_name}
 * （需删除后重新添加）。</p>
 */
public class ModelUpdateRequest {

    @Size(max = 50, message = "长度不能超过 50 个字符")
    private String displayName;

    @Size(max = 200, message = "长度不能超过 200 个字符")
    private String baseUrl;

    private Boolean supportsVision;

    private Boolean enableThinking;

    private Boolean isActive;

    private Integer sortOrder;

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
