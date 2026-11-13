package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 多 Agent 编排请求体，对应 {@code python-internal.yaml#SupervisorTaskRequest}（M1-E）。
 *
 * <p>Java 依据子任务描述在 {@code tasks} 表建好子任务行（{@code parent_task_id} 非空）后，
 * 下发各子任务 {@code task_id} 与对应 Agent 完整配置，触发
 * {@code POST /api/v1/tasks/supervisor}（调度器排程 → 参数化 worker 并行 → 管理者汇总）。</p>
 */
public class SupervisorTaskPayload {

    private Long parentTaskId;

    private Long userId;

    /** 会话标识（P4.5 §7.1）：Python 用它拼 worker 的 {@code {session_id}:{task_id}}。 */
    private String sessionId;

    /** 父任务 run ID（P5/D4）：对应 {@code task_runs.run_id}，Python 回调/心跳原样带回。 */
    private String runId;

    private String workspacePath;

    private String commandMode;

    private List<SubtaskDescriptorPayload> subtasks;

    private List<AgentConfigPayload> agentConfigs;

    private Boolean reportStatus;

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public List<SubtaskDescriptorPayload> getSubtasks() {
        return subtasks;
    }

    public void setSubtasks(List<SubtaskDescriptorPayload> subtasks) {
        this.subtasks = subtasks;
    }

    public List<AgentConfigPayload> getAgentConfigs() {
        return agentConfigs;
    }

    public void setAgentConfigs(List<AgentConfigPayload> agentConfigs) {
        this.agentConfigs = agentConfigs;
    }

    public Boolean getReportStatus() {
        return reportStatus;
    }

    public void setReportStatus(Boolean reportStatus) {
        this.reportStatus = reportStatus;
    }
}