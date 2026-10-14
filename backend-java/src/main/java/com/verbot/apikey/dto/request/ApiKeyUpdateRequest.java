package com.verbot.apikey.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 更新 API Key 请求体，对应 {@code contracts/openapi/java-api.yaml#ApiKeyUpdateRequest}（文档 4.3）。
 *
 * <p>可更新 {@code alias / model_name / base_url / is_active}；<b>不支持更新 api_key</b>
 * （密文与掩码不可变，需删除后重新添加）。所有字段可选，仅更新显式传入的字段。</p>
 */
public class ApiKeyUpdateRequest {

    @Size(max = 50, message = "alias 长度不能超过 50")
    private String alias;

    @Size(max = 50, message = "model_name 长度不能超过 50")
    private String modelName;

    @Size(max = 200, message = "base_url 长度不能超过 200")
    private String baseUrl;

    private Boolean isActive;

    public String getAlias() {
        return alias;
    }

    public void setAlias(String alias) {
        this.alias = alias;
    }

    public String getModelName() {
        return modelName;
    }

    public void setModelName(String modelName) {
        this.modelName = modelName;
    }

    public String getBaseUrl() {
        return baseUrl;
    }

    public void setBaseUrl(String baseUrl) {
        this.baseUrl = baseUrl;
    }

    public Boolean getIsActive() {
        return isActive;
    }

    public void setIsActive(Boolean isActive) {
        this.isActive = isActive;
    }
}
