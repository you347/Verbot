package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 自动拆解返回的候选子任务项（Python -> Java，WB-7A Stage A）。
 *
 * <p>{@code dependsOn} 为本次结果内的下标（0 起），由 Python 校验无自环/无环；
 * 本卡只展示、不落库（decompose 零副作用，用户确认后才走既有 supervise）。</p>
 */
public class DecomposeSubtaskPayload {

    private Long agentId;

    private String description;

    private List<Integer> dependsOn;

    private String reason;

    public DecomposeSubtaskPayload() {
    }

    public DecomposeSubtaskPayload(Long agentId, String description,
                                   List<Integer> dependsOn, String reason) {
        this.agentId = agentId;
        this.description = description;
        this.dependsOn = dependsOn;
        this.reason = reason;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public List<Integer> getDependsOn() {
        return dependsOn;
    }

    public void setDependsOn(List<Integer> dependsOn) {
        this.dependsOn = dependsOn;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }
}