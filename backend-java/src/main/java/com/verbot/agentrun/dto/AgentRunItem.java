package com.verbot.agentrun.dto;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonPropertyOrder;

import java.time.LocalDateTime;

/**
 * AgentRun 只读投影行（WB-7 · D1 已签口径：读模型优先，不建表）。
 *
 * <p>数据来源仅 {@code tasks + task_runs + agent_configs}：</p>
 * <ul>
 *   <li>{@code agent_run_id} = {@code task_runs.run_id}（运行态唯一真源）；</li>
 *   <li>{@code parent_task_id} = {@code tasks.parent_task_id}；</li>
 *   <li>{@code parent_agent_id} = 父任务行的 {@code agent_id}（读侧 join 派生，不改事件 payload）；</li>
 *   <li>{@code agent_name} = {@code agent_configs.name}（只读；不返回 system_prompt/api_key）。</li>
 * </ul>
 *
 * <p>字段顺序与卡面 §3 的示例一致；类内保持 camelCase，对外由 Jackson 全局 snake_case 输出。
 * <b>类级 {@code @JsonInclude(ALWAYS)}</b>：卡面示例要求根任务也显式输出
 * {@code "parent_task_id": null / "parent_agent_id": null}（全局配置是 non_null，
 * 不覆盖会把 null 键整个吞掉，破坏读模型形状）。</p>
 */
@JsonInclude(JsonInclude.Include.ALWAYS)
@JsonPropertyOrder({"agentRunId", "taskId", "parentTaskId", "parentAgentId", "agentId",
        "agentName", "status", "runState", "attemptNo", "startedAt", "endedAt",
        "endedReason", "workspacePath", "summary"})
public class AgentRunItem {

    /** 运行 ID（= task_runs.run_id，D1：agent_run_id 不另建）。 */
    private String agentRunId;

    /** 任务 ID（tasks.id）。 */
    private Long taskId;

    /** 父任务 ID（tasks.parent_task_id）；顶层任务为 null。 */
    private Long parentTaskId;

    /** 父任务执行 Agent（父任务 tasks.agent_id 读侧派生）；无父为 null。 */
    private Long parentAgentId;

    /** 执行 Agent ID（tasks.agent_id）。 */
    private Long agentId;

    /** Agent 名称（agent_configs.name）；Agent 行缺失时为 null。 */
    private String agentName;

    /** 任务状态（tasks.status：created/planning/executing/waiting_input/done/error/retrying/cancelled）。 */
    private String status;

    /** 运行态（task_runs.state：pending/running/ended）。 */
    private String runState;

    /** 第几次执行（task_runs.attempt_no，从 1 开始）。 */
    private Integer attemptNo;

    /** run 开始时间（task_runs.started_at，可空）。 */
    private LocalDateTime startedAt;

    /** run 结束时间（task_runs.ended_at，可空）。 */
    private LocalDateTime endedAt;

    /** 结束原因（completed/error/cancelled/restarted/revoked/superseded，可空）。 */
    private String endedReason;

    /** 任务工作区（tasks.workspace_path）。 */
    private String workspacePath;

    /** 任务结果摘要（tasks.result_summary，可空）。 */
    private String summary;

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

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public Long getParentAgentId() {
        return parentAgentId;
    }

    public void setParentAgentId(Long parentAgentId) {
        this.parentAgentId = parentAgentId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getAgentName() {
        return agentName;
    }

    public void setAgentName(String agentName) {
        this.agentName = agentName;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getRunState() {
        return runState;
    }

    public void setRunState(String runState) {
        this.runState = runState;
    }

    public Integer getAttemptNo() {
        return attemptNo;
    }

    public void setAttemptNo(Integer attemptNo) {
        this.attemptNo = attemptNo;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public void setStartedAt(LocalDateTime startedAt) {
        this.startedAt = startedAt;
    }

    public LocalDateTime getEndedAt() {
        return endedAt;
    }

    public void setEndedAt(LocalDateTime endedAt) {
        this.endedAt = endedAt;
    }

    public String getEndedReason() {
        return endedReason;
    }

    public void setEndedReason(String endedReason) {
        this.endedReason = endedReason;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getSummary() {
        return summary;
    }

    public void setSummary(String summary) {
        this.summary = summary;
    }
}