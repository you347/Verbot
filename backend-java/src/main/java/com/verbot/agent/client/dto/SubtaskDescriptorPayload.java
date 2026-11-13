package com.verbot.agent.client.dto;

import java.util.List;

/**
 * 子任务描述符，对应 {@code python-internal.yaml#SubtaskDescriptor}（M1-E）。
 *
 * <p>业务表只有 Java 能写（ADR §5）：子任务行（{@code tasks.parent_task_id} 非空）
 * 由 Java 创建，{@link #taskId} 即其主键，Python 仅据此执行并经回调更新状态。</p>
 */
public class SubtaskDescriptorPayload {

    private Long taskId;

    private Long agentId;

    private String description;

    private Long parentTaskId;

    private List<Long> dependsOn;

    private Long workspaceId;

    private String commandMode;

    /** 子任务 run ID（P5/D4）：对应 {@code task_runs.run_id}，Python 回调/心跳原样带回。 */
    private String runId;

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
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

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public List<Long> getDependsOn() {
        return dependsOn;
    }

    public void setDependsOn(List<Long> dependsOn) {
        this.dependsOn = dependsOn;
    }

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }
}