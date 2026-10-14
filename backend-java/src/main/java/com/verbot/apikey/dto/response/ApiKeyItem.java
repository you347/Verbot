package com.verbot.apikey.dto.response;

import java.time.LocalDateTime;

/**
 * API Key 列表项 / 新建、更新响应项，对应 {@code contracts/openapi/java-api.yaml#ApiKey}（文档 4.1）。
 *
 * <p>安全说明：<b>只返回掩码 key_mask，绝不返回明文或密文</b>
 * （{@code encrypted_key} 不进入本 DTO）。对外字段名经 Jackson snake_case 映射为
 * {@code id / provider / alias / key_mask / model_name / base_url / is_active / created_at}。</p>
 */
public class ApiKeyItem {

    private Long id;

    private String provider;

    private String alias;

    /** Key 掩码（如 sk-****abcd），非明文。 */
    private String keyMask;

    private String modelName;

    private String baseUrl;

    private Boolean isActive;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getProvider() {
        return provider;
    }

    public void setProvider(String provider) {
        this.provider = provider;
    }

    public String getAlias() {
        return alias;
    }

    public void setAlias(String alias) {
        this.alias = alias;
    }

    public String getKeyMask() {
        return keyMask;
    }

    public void setKeyMask(String keyMask) {
        this.keyMask = keyMask;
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

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
