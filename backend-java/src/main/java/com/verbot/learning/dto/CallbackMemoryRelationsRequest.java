package com.verbot.learning.dto;

import java.util.List;

/**
 * Reflect relations 回调请求（LA-13 可选图谱）。
 */
public class CallbackMemoryRelationsRequest {

    private Long taskId;
    private String runId;
    private Long userId;
    private Long agentId;
    private List<CallbackMemoryRelationItem> relations;

    public Long getTaskId() { return taskId; }
    public void setTaskId(Long taskId) { this.taskId = taskId; }
    public String getRunId() { return runId; }
    public void setRunId(String runId) { this.runId = runId; }
    public Long getUserId() { return userId; }
    public void setUserId(Long userId) { this.userId = userId; }
    public Long getAgentId() { return agentId; }
    public void setAgentId(Long agentId) { this.agentId = agentId; }
    public List<CallbackMemoryRelationItem> getRelations() { return relations; }
    public void setRelations(List<CallbackMemoryRelationItem> relations) { this.relations = relations; }
}
