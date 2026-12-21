package com.verbot.learning.dto;

import java.util.List;

/**
 * Reflect next_actions 提案回调请求（LA-14，POST /api/v1/callback/learning/autonomy-proposals）。
 */
public class CallbackReflectProposalsRequest {

    private Long taskId;
    private String runId;
    private Long userId;
    private Long agentId;
    private List<CallbackReflectProposalAction> actions;

    public Long getTaskId() { return taskId; }
    public void setTaskId(Long taskId) { this.taskId = taskId; }
    public String getRunId() { return runId; }
    public void setRunId(String runId) { this.runId = runId; }
    public Long getUserId() { return userId; }
    public void setUserId(Long userId) { this.userId = userId; }
    public Long getAgentId() { return agentId; }
    public void setAgentId(Long agentId) { this.agentId = agentId; }
    public List<CallbackReflectProposalAction> getActions() { return actions; }
    public void setActions(List<CallbackReflectProposalAction> actions) { this.actions = actions; }
}
