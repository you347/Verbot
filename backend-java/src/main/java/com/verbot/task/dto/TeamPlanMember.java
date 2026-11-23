package com.verbot.task.dto;

import java.util.List;

/**
 * 团队成员方案（WB-14 Stage C1，{@code team_plan_v1.members[]}）。
 *
 * <p>依据：{@code doc/电子规划/ag/cards/WB-14-TEAM-PLAN.md} §2（成员键冻结清单：
 * {@code key/role/agent_id/description/depends_on/budget/tool_allowlist/permission_mode/
 * isolation/write_scope/critical}）。</p>
 *
 * <p>字段语义：</p>
 * <ul>
 *   <li>{@code key}：计划内唯一标识（1..32 位字母/数字/下划线/连字符），依赖按 key 引用；</li>
 *   <li>{@code role}：角色短标签（advisory，仅预览/快照展示）；</li>
 *   <li>{@code agentId}：必须是当前用户未删除 Agent；</li>
 *   <li>{@code description}：成员任务说明（≤500 字；不传父历史/CoT）；</li>
 *   <li>{@code dependsOn}：其它成员的 key（无自环、无环）；</li>
 *   <li>{@code budget}：成员 token 预算（正整数；Σ ≤ 父剩余预算）；</li>
 *   <li>{@code toolAllowlist}：只收紧的工具白名单（父 mandate ∩ 子 Agent 技能
 *       ∩ 本清单）；空/缺省 = 不强收窄；</li>
 *   <li>{@code permissionMode}：{@code read_only/workspace_write/danger_full_access}，
 *       {@code auto} 归一为 {@code workspace_write}，null = 沿用父模式（执行侧取 min）；</li>
 *   <li>{@code isolation}：{@code shared|worktree}（缺省 shared）；worktree 需父工作区为
 *       git 仓库根（Java 只做形态/前置校验，不执行 git）；</li>
 *   <li>{@code writeScope}：写作用域引用（形态同 Stage B {@link DelegateWriteScope}）；</li>
 *   <li>{@code critical}：该成员失败是否导致团队 error（本卡只校验/留痕，WB-15 执行用）。</li>
 * </ul>
 */
public class TeamPlanMember {

    private String key;

    private String role;

    private Long agentId;

    private String description;

    private List<String> dependsOn;

    private Integer budget;

    private List<String> toolAllowlist;

    private String permissionMode;

    private String isolation;

    private DelegateWriteScope writeScope;

    private Boolean critical;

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

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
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

    public List<String> getToolAllowlist() {
        return toolAllowlist;
    }

    public void setToolAllowlist(List<String> toolAllowlist) {
        this.toolAllowlist = toolAllowlist;
    }

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }

    public String getIsolation() {
        return isolation;
    }

    public void setIsolation(String isolation) {
        this.isolation = isolation;
    }

    public DelegateWriteScope getWriteScope() {
        return writeScope;
    }

    public void setWriteScope(DelegateWriteScope writeScope) {
        this.writeScope = writeScope;
    }

    public Boolean getCritical() {
        return critical;
    }

    public void setCritical(Boolean critical) {
        this.critical = critical;
    }
}