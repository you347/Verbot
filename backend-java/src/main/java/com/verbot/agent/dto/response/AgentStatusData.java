package com.verbot.agent.dto.response;

import java.util.List;

/**
 * Agent 实时状态列表，对应 {@code java-api.yaml#AgentStatusData}（文档 5.9）。
 */
public class AgentStatusData {

    private List<AgentRealtimeStatus> agents;

    public AgentStatusData() {
    }

    public AgentStatusData(List<AgentRealtimeStatus> agents) {
        this.agents = agents;
    }

    public List<AgentRealtimeStatus> getAgents() {
        return agents;
    }

    public void setAgents(List<AgentRealtimeStatus> agents) {
        this.agents = agents;
    }
}