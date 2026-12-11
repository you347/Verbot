package com.verbot.mcp.dto.response;

/**
 * 内置 MCP 预设模板的环境变量字段说明（java-api.yaml#McpPreset.env_fields）。
 */
public class McpPresetEnvField {

    private String key;

    private String label;

    private Boolean required;

    /** 是否敏感（前端用密码框，响应只回掩码）。 */
    private Boolean secret;

    public McpPresetEnvField() {
    }

    public McpPresetEnvField(String key, String label, Boolean required, Boolean secret) {
        this.key = key;
        this.label = label;
        this.required = required;
        this.secret = secret;
    }

    public String getKey() {
        return key;
    }

    public void setKey(String key) {
        this.key = key;
    }

    public String getLabel() {
        return label;
    }

    public void setLabel(String label) {
        this.label = label;
    }

    public Boolean getRequired() {
        return required;
    }

    public void setRequired(Boolean required) {
        this.required = required;
    }

    public Boolean getSecret() {
        return secret;
    }

    public void setSecret(Boolean secret) {
        this.secret = secret;
    }
}
