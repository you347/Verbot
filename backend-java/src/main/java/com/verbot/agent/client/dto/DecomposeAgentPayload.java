package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 自动拆解可选的 Agent 简目项（Java -> Python，WB-7A Stage A）。
 *
 * <p>只下发 id/name/description/skills，<b>不含</b> API key、system_prompt、
 * 工作区文件内容（卡 §3.2 / Q-D1）。</p>
 */
public class DecomposeAgentPayload {

    private Long agentId;

    private String name;

    private String description;

    private List<String> tools;

    public DecomposeAgentPayload() {
    }

    public DecomposeAgentPayload(Long agentId, String name, String description,
                                 List<String> tools) {
        this.agentId = agentId;
        this.name = name;
        this.description = description;
        this.tools = tools;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public List<String> getTools() {
        return tools;
    }

    public void setTools(List<String> tools) {
        this.tools = tools;
    }
}