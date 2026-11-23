package com.verbot.task.dto;

import java.util.ArrayList;
import java.util.List;

/**
 * 团队成员执行载荷（WB-15，Java → Python 内部 {@code /team-run}）。
 *
 * <p>只承载 WB-14 已创建的既有实体引用与计划字段；Python 不创建 run/task/mandate。
 * 字段名随容器 {@code ObjectMapper}（snake_case）序列化为
 * {@code task_id/run_id/agent_id/depends_on/...}。</p>
 */
public class TeamRunMemberPayload {

    private String key;

    private String role;

    private String description;

    private Long taskId;

    private String runId;

    private Long agentId;

    /** 依赖成员的 {@code task_id}（计划 key 已在 Java 侧映射）。 */
    private List<Long> dependsOn = new ArrayList<>();

    /** 成员预算（回显；WB-14 已写入子任务 token_budget，不重复分配）。 */
    private Integer budget;

    private Boolean critical;

    private String isolation;

    private String permissionMode;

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

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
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

    public String getIsolation() {
        return isolation;
    }

    public void setIsolation(String isolation) {
        this.isolation = isolation;
    }

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }
}