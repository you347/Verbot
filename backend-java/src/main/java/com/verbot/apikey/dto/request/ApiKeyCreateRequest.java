package com.verbot.apikey.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 新建 API Key 请求体，对应 {@code contracts/openapi/java-api.yaml#ApiKeyCreateRequest}（文档 4.2）。
 *
 * <p>命名说明：Java 字段 camelCase，由 {@code spring.jackson.property-naming-strategy: SNAKE_CASE}
 * 全局映射为 {@code provider / alias / api_key / model_name / base_url}，故 {@code apiKey}
 * 对外即 {@code api_key}，不要为了对外格式把字段写成下划线（ADR §7 / D5）。</p>
 *
 * <p>安全说明：{@code apiKey} 为明文，仅在内存中短暂存在，加密后即丢弃，
 * <b>不落盘、不写日志、不回显</b>（{@code doc/安全沙箱设计.md §五}）。</p>
 */
public class ApiKeyCreateRequest {

    @NotBlank(message = "provider 不能为空")
    @Size(max = 30, message = "provider 长度不能超过 30")
    private String provider;

    @NotBlank(message = "alias 不能为空")
    @Size(max = 50, message = "alias 长度不能超过 50")
    private String alias;

    @NotBlank(message = "api_key 不能为空")
    @Size(max = 512, message = "api_key 长度不能超过 512")
    private String apiKey;

    @NotBlank(message = "model_name 不能为空")
    @Size(max = 50, message = "model_name 长度不能超过 50")
    private String modelName;

    @Size(max = 200, message = "base_url 长度不能超过 200")
    private String baseUrl;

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

    public String getApiKey() {
        return apiKey;
    }

    public void setApiKey(String apiKey) {
        this.apiKey = apiKey;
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
}
