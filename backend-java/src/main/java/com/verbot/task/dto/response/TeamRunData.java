package com.verbot.task.dto.response;

import java.util.ArrayList;
import java.util.List;

/**
 * 团队执行响应（WB-15）：父任务团队状态 + 成员当前投影。
 *
 * <p>{@code teamRunState} 取值：{@code running}（已启动/已在运行）或 {@code ended}
 * （父任务已终态或全部成员 run 已结束）。成员状态直接投影 {@code tasks.status}，
 * 不新增状态机。</p>
 */
public class TeamRunData {

    private Long parentTaskId;

    private String teamRunState;

    /** true = 本次请求未启动新 runner（幂等重放）。 */
    private Boolean idempotent;

    private List<Member> members = new ArrayList<>();

    public TeamRunData() {
    }

    public TeamRunData(Long parentTaskId, String teamRunState, Boolean idempotent,
                       List<Member> members) {
        this.parentTaskId = parentTaskId;
        this.teamRunState = teamRunState;
        this.idempotent = idempotent;
        this.members = members;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public String getTeamRunState() {
        return teamRunState;
    }

    public void setTeamRunState(String teamRunState) {
        this.teamRunState = teamRunState;
    }

    public Boolean getIdempotent() {
        return idempotent;
    }

    public void setIdempotent(Boolean idempotent) {
        this.idempotent = idempotent;
    }

    public List<Member> getMembers() {
        return members;
    }

    public void setMembers(List<Member> members) {
        this.members = members;
    }

    /** 成员投影（来自 WB-14 快照 + 子任务/run 行，不伪造状态）。 */
    public static class Member {

        private String key;

        private String role;

        private Long taskId;

        private String runId;

        private Long agentId;

        private String status;

        private List<Long> dependsOn = new ArrayList<>();

        private Integer budget;

        private Boolean critical;

        public Member() {
        }

        public Member(String key, String role, Long taskId, String runId, Long agentId,
                      String status, List<Long> dependsOn, Integer budget, Boolean critical) {
            this.key = key;
            this.role = role;
            this.taskId = taskId;
            this.runId = runId;
            this.agentId = agentId;
            this.status = status;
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

        public Long getTaskId() {
            return taskId;
        }

        public void setTaskId(Long taskId) {
            this.taskId = taskId;
        }

        public String getRunId() {
            return runId;
        }

        public void setRunId(String runId) {
            this.runId = runId;
        }

        public Long getAgentId() {
            return agentId;
        }

        public void setAgentId(Long agentId) {
            this.agentId = agentId;
        }

        public String getStatus() {
            return status;
        }

        public void setStatus(String status) {
            this.status = status;
        }

        public List<Long> getDependsOn() {
            return dependsOn;
        }

        public void setDependsOn(List<Long> dependsOn) {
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