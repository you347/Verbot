package com.verbot.agentrun.dto;

import com.fasterxml.jackson.annotation.JsonPropertyOrder;

/**
 * AgentRun stop 响应（WB-9）。
 *
 * <p>{@code POST /api/v1/agent-runs/{agent_run_id}/stop} 的 data：只回显被停止的
 * run 与反查到的 task，以及**既有** {@code TaskService.stop} 返回的状态
 * （{@code cancelled}）；不新增任务状态、不新增 WS 事件。</p>
 *
 * <p>类内 camelCase，对外由 Jackson 全局 snake_case 输出
 * （{@code agent_run_id / task_id / status}）。</p>
 */
@JsonPropertyOrder({"agentRunId", "taskId", "status"})
public class AgentRunStopData {

    /** 运行 ID（= task_runs.run_id）。 */
    private String agentRunId;

    /** 反查到的任务 ID（tasks.id）。 */
    private Long taskId;

    /** 停止后的任务状态（既有 stop 语义：cancelled）。 */
    private String status;

    public AgentRunStopData() {
    }

    public AgentRunStopData(String agentRunId, Long taskId, String status) {
        this.agentRunId = agentRunId;
        this.taskId = taskId;
        this.status = status;
    }

    public String getAgentRunId() {
        return agentRunId;
    }

    public void setAgentRunId(String agentRunId) {
        this.agentRunId = agentRunId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }
}