package com.verbot.task.dto.response;

import com.verbot.task.dto.TeamPlanV1;

import java.util.List;

/**
 * 团队方案确认响应 data（WB-14）。
 *
 * <p>确认成功后返回每名成员的实际落地引用：{@code task_id}（子任务行）与
 * {@code agent_run_id}（{@code task_runs.run_id}，满足 {@code agent_run_id = run_id}）。
 * 同一 plan 重放返回首次结果并置 {@code replayed=true}，不重复建子任务/run/mandate。</p>
 */
public class TeamPlanConfirmData {

    private Long parentTaskId;

    /** 已确认的 {@code team_plan_v1} 快照（与请求一致）。 */
    private TeamPlanV1 teamPlan;

    private List<MemberResult> members;

    /** true = 幂等重放（本次未写库）。 */
    private Boolean replayed;

    public TeamPlanConfirmData() {
    }

    public TeamPlanConfirmData(Long parentTaskId, TeamPlanV1 teamPlan,
                               List<MemberResult> members, Boolean replayed) {
        this.parentTaskId = parentTaskId;
        this.teamPlan = teamPlan;
        this.members = members;
        this.replayed = replayed;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public TeamPlanV1 getTeamPlan() {
        return teamPlan;
    }

    public void setTeamPlan(TeamPlanV1 teamPlan) {
        this.teamPlan = teamPlan;
    }

    public List<MemberResult> getMembers() {
        return members;
    }

    public void setMembers(List<MemberResult> members) {
        this.members = members;
    }

    public Boolean getReplayed() {
        return replayed;
    }

    public void setReplayed(Boolean replayed) {
        this.replayed = replayed;
    }

    /** 成员落地引用（key/role/agent_id + task_id/agent_run_id + 计划字段回显）。 */
    public static class MemberResult {

        private String key;

        private String role;

        private Long agentId;

        private Long taskId;

        private String agentRunId;

        private List<String> dependsOn;

        private Integer budget;

        private Boolean critical;

        public MemberResult() {
        }

        public MemberResult(String key, String role, Long agentId, Long taskId,
                            String agentRunId, List<String> dependsOn, Integer budget,
                            Boolean critical) {
            this.key = key;
            this.role = role;
            this.agentId = agentId;
            this.taskId = taskId;
            this.agentRunId = agentRunId;
            this.dependsOn = dependsOn;
            this.budget = budget;
            this.critical = critical;
        }

        public String getKey() {
            return key;
        }

        public void setKey(String key) {
            this.key = key;
        }

        public String getRole() {
            return role;
        }

        public void setRole(String role) {
            this.role = role;
        }

        public Long getAgentId() {
            return agentId;
        }

        public void setAgentId(Long agentId) {
            this.agentId = agentId;
        }

        public Long getTaskId() {
            return taskId;
        }

        public void setTaskId(Long taskId) {
            this.taskId = taskId;
        }

        public String getAgentRunId() {
            return agentRunId;
        }

        public void setAgentRunId(String agentRunId) {
            this.agentRunId = agentRunId;
        }

        public List<String> getDependsOn() {
            return dependsOn;
        }

        public void setDependsOn(List<String> dependsOn) {
            this.dependsOn = dependsOn;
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
    }
}