package com.verbot.agent.client.dto;

/**
 * 启动 Agent 请求体，对应 {@code python-internal.yaml#AgentStartRequest}。
 *
 * <p>安全说明：{@link #apiKey} 为解密后的模型密钥明文，仅在本请求体内一次性下发；
 * <b>不落盘、不写日志、不返回前端</b>。本类刻意不覆写 {@code toString()}
 * 以避免密钥被意外打印（默认 {@code Object.toString()} 不含字段值）。</p>
 */
public class AgentStartPayload {

    private Long userId;

    private AgentConfigPayload agentConfig;

    private String apiKey;

    public AgentStartPayload() {
    }

    public AgentStartPayload(Long userId, AgentConfigPayload agentConfig, String apiKey) {
        this.userId = userId;
        this.agentConfig = agentConfig;
        this.apiKey = apiKey;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public AgentConfigPayload getAgentConfig() {
        return agentConfig;
    }

    public void setAgentConfig(AgentConfigPayload agentConfig) {
        this.agentConfig = agentConfig;
    }

    public String getApiKey() {
        return apiKey;
    }

    public void setApiKey(String apiKey) {
        this.apiKey = apiKey;
    }
}