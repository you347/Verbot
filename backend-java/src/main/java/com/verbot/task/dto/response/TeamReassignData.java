package com.verbot.task.dto.response;

import com.fasterxml.jackson.annotation.JsonPropertyOrder;

import java.util.ArrayList;
import java.util.List;

/**
 * 团队成员显式改派响应（WB-17 Stage C2，additive）。
 *
 * <p>卡 §2 冻结的最小字段：{@code new_task_id / new_agent_run_id / replaced_run_id}；
 * 本类额外回显 {@code parent_task_id / replaced_task_id / agent_id / budget / critical /
 * permission_mode / allowed_tools / replayed}，均为只读投影（不改既有响应形状）。</p>
 *
 * <p>{@code new_agent_run_id = task_runs.run_id}（改派时创建的新 run，state=pending）；
 * {@code replayed=true} 表示同一 {@code (parent, replaced_run_id, 请求指纹)} 的重放，
 * 本次未新建任何行。旧 run/任务始终保留。{@code permission_mode/allowed_tools} 为
 * 「沿用原成员并取交集」后的实际值，供审计/UI 展示（不落 tasks 列）。</p>
 */
@JsonPropertyOrder({"parentTaskId", "newTaskId", "newAgentRunId", "replacedTaskId",
        "replacedRunId", "agentId", "budget", "critical", "permissionMode", "allowedTools",
        "replayed"})
public class TeamReassignData {

    private Long parentTaskId;

    private Long newTaskId;

    private String newAgentRunId;

    private Long replacedTaskId;

    private String replacedRunId;

    private Long agentId;

    private Integer budget;

    private Boolean critical;

    /** 沿用的成员权限模式（来自 team_plan_v1 快照；可空）。 */
    private String permissionMode;

    /** 实际签发的收窄工具集（父 mandate ∩ 原成员 mandate ∩ 新 Agent 技能）。 */
    private List<String> allowedTools = new ArrayList<>();

    /** true = 幂等重放（本次未写库）。 */
    private Boolean replayed;

    public TeamReassignData() {
    }

    public TeamReassignData(Long parentTaskId, Long newTaskId, String newAgentRunId,
                            Long replacedTaskId, String replacedRunId, Long agentId,
                            Integer budget, Boolean critical, String permissionMode,
                            List<String> allowedTools, Boolean replayed) {
        this.parentTaskId = parentTaskId;
        this.newTaskId = newTaskId;
        this.newAgentRunId = newAgentRunId;
        this.replacedTaskId = replacedTaskId;
        this.replacedRunId = replacedRunId;
        this.agentId = agentId;
        this.budget = budget;
        this.critical = critical;
        this.permissionMode = permissionMode;
        this.allowedTools = allowedTools == null ? new ArrayList<>() : new ArrayList<>(allowedTools);
        this.replayed = replayed;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public Long getNewTaskId() {
        return newTaskId;
    }

    public void setNewTaskId(Long newTaskId) {
        this.newTaskId = newTaskId;
    }

    public String getNewAgentRunId() {
        return newAgentRunId;
    }

    public void setNewAgentRunId(String newAgentRunId) {
        this.newAgentRunId = newAgentRunId;
    }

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

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }

    public List<String> getAllowedTools() {
        return allowedTools;
    }

    public void setAllowedTools(List<String> allowedTools) {
        this.allowedTools = allowedTools == null ? new ArrayList<>() : new ArrayList<>(allowedTools);
    }

    public Boolean getReplayed() {
        return replayed;
    }

    public void setReplayed(Boolean replayed) {
        this.replayed = replayed;
    }
}