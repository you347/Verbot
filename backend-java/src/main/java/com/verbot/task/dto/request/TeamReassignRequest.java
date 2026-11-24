package com.verbot.task.dto.request;

/**
 * 团队成员显式改派请求（WB-17 Stage C2，additive）。
 *
 * <p>端点：{@code POST /api/v1/tasks/{parent_task_id}/team-reassign}。</p>
 *
 * <p>语义：用户主动把父任务下的一个成员子任务/run 替换为**同一父任务下的新子任务**；
 * 旧 run/任务保留（不删除、不取消、不自动停止），新子任务在同一事务内创建
 * 子任务行 + 子 run + 收窄 mandate（mandate.origin 沿用既有枚举 {@code user}，
 * {@code origin_ref} 记录被替换 run 与本次结果，用于审计与重放幂等）。
 * <b>不自动启动执行、不自动重试、不新增状态/事件/WS/表列</b>。</p>
 *
 * <p>字段（snake_case 由全局 Jackson 命名策略输出）：</p>
 * <ul>
 *   <li>{@code replaced_task_id}：必填，被替换成员子任务 ID（必须属于该父任务）；</li>
 *   <li>{@code replaced_run_id}：必填，被替换成员的 run ID（必须属于该子任务且为最新 attempt，
 *       且 run 已结束——运行中请先显式 stop，本接口不会自动停止/重试）；</li>
 *   <li>{@code agent_id}：可选，新 Agent（缺省沿用被替换成员的 Agent；必须属于当前用户）；</li>
 *   <li>{@code description}：可选，新成员任务描述（≤500 字；缺省沿用被替换成员的描述）；</li>
 *   <li>{@code budget}：可选，新成员 token 预算（≤ 父任务剩余预算；缺省沿用被替换成员预算）；</li>
 *   <li>{@code critical}：可选，新成员 critical 标记（仅审计/展示回显，不落地 tasks 列）；</li>
 *   <li>{@code reason}：可选，改派原因（≤200 字，仅审计回显，不新增事件类型）。</li>
 * </ul>
 */
public class TeamReassignRequest {

    private Long replacedTaskId;

    private String replacedRunId;

    private Long agentId;

    private String description;

    private Integer budget;

    private Boolean critical;

    private String reason;

    public Long getReplacedTaskId() {
        return replacedTaskId;
    }

    public void setReplacedTaskId(Long replacedTaskId) {
        this.replacedTaskId = replacedTaskId;
    }

    public String getReplacedRunId() {
        return replacedRunId;
    }

    public void setReplacedRunId(String replacedRunId) {
        this.replacedRunId = replacedRunId;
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

    public Integer getBudget() {
        return budget;
    }

    public void setBudget(Integer budget) {
        this.budget = budget;
    }

    public Boolean getCritical() {
        return critical;
    }

    public void setCritical(Boolean critical) {
        this.critical = critical;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }
}