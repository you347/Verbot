package com.verbot.agent.dto.response;

/**
 * Agent 启停响应 data，对应 {@code java-api.yaml} start / stop（文档 5.8）。
 */
public class AgentActionData {

    private Long agentId;

    private String status;

    private String message;

    public AgentActionData() {
    }

    public AgentActionData(Long agentId, String status, String message) {
        this.agentId = agentId;
        this.status = status;
        this.message = message;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }
}