package com.verbot.task.dto.request;

import com.verbot.task.dto.DelegateWriteScope;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 内部 delegate 请求体（WB-8 / L1-C3），对应
 * {@code java-api.yaml#InternalDelegateRequest}。
 *
 * <p>由 Python 父 Agent 的 {@code delegate} 工具经 {@code X-Internal-Key} 通道提交；
 * <b>没有</b> {@code user_id} 字段——父任务归属只由内部信任链 + {@code tasks.user_id}
 * 决定，不采信外部自报（卡 §1）。</p>
 *
 * <p>字段语义：</p>
 * <ul>
 *   <li>{@code description}：子任务说明（唯一任务入口；D3 不传父历史/CoT）；</li>
 *   <li>{@code constraints}/{@code references}：可选，随 description 一起组成子 run 的
 *       隔离上下文（约束为硬规则文本，引用只放 id/path，不放正文）；</li>
 *   <li>{@code tool_allowlist}：只能是「父 mandate ∩ 子 agent 技能」的子集，超出即拒绝；</li>
 *   <li>{@code budget}：子任务 token 预算（≤ 父任务剩余预算）；</li>
 *   <li>{@code context_policy}：首版仅允许 {@code isolated}；</li>
 *   <li>{@code depends_on}：同父任务下既有子任务 id（WB-8 同步执行下仅做校验与回显）。</li>
 * </ul>
 *
 * <p>WB-11 / D6 additive：{@code isolation}（shared|worktree，缺省 shared）、
 * {@code write_scope}（写作用域引用）、{@code base_ref}（worktree 基线 revision）。
 * Java 只校验形态/枚举并回显；git 操作与 unique-writer 由 Python 执行。</p>
 */
public class InternalDelegateRequest {

    @NotNull(message = "agent_id 不能为空")
    private Long agentId;

    @NotBlank(message = "description 不能为空")
    @Size(max = 4000, message = "description 不能超过 4000 字符")
    private String description;

    /** 角色标签（advisory；无对应业务列，仅回显/D4 使用）。 */
    @Size(max = 64, message = "role 不能超过 64 字符")
    private String role;

    private List<Long> dependsOn;

    /** 命令模式：首版只接受 goal（子 run 默认禁用 plan，避免等待用户确认卡死父任务）。 */
    private String commandMode;

    private List<String> toolAllowlist;

    /** 子任务 token 预算（null = 不限制；不得超过父任务剩余预算）。 */
    private Integer budget;

    /** 上下文策略：首版仅 isolated（prompt+constraints+refs，不传父历史/CoT）。 */
    private String contextPolicy;

    /**
     * 请求的权限模式（WB-10 / D7，可选）：仅 {@code read_only/workspace_write/auto/danger_full_access}。
     *
     * <p>最终模式只收紧：{@code auto} 对子 run 归一为 {@code workspace_write}；
     * 父/子 Agent 的模式来源（DB 列）本卡不新增，执行侧在 Python 再与父全局模式取 min。</p>
     */
    private String permissionMode;

    /**
     * 工作区隔离（WB-11 / D6，可选）：{@code shared}（缺省，共享父工作区）或
     * {@code worktree}（独立 git worktree+branch，由 Python 创建）。非法枚举拒绝。
     */
    @Size(max = 16, message = "isolation 不能超过 16 字符")
    private String isolation;

    /** 写作用域引用（WB-11，可选）：Java 只校验形态并回显；实际冲突拒绝在 Python。 */
    private DelegateWriteScope writeScope;

    /** worktree 基线 revision（WB-11，可选；仅 isolation=worktree 有意义）。 */
    @Size(max = 200, message = "base_ref 不能超过 200 字符")
    private String baseRef;

    /** 硬约束（权限/只读/数量上限等），随任务说明传入子 run。 */
    @Size(max = 10, message = "constraints 最多 10 条")
    private List<@Size(max = 500, message = "单条 constraint 不能超过 500 字符") String> constraints;

    /** 引用（message:id / step:task:order / artifact:id / path:...），只放引用不放正文。 */
    @Size(max = 20, message = "references 最多 20 条")
    private List<@Size(max = 300, message = "单条 reference 不能超过 300 字符") String> references;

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

    public String getRole() {
        return role;
    }

    public void setRole(String role) {
        this.role = role;
    }

    public List<Long> getDependsOn() {
        return dependsOn;
    }

    public void setDependsOn(List<Long> dependsOn) {
        this.dependsOn = dependsOn;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public List<String> getToolAllowlist() {
        return toolAllowlist;
    }

    public void setToolAllowlist(List<String> toolAllowlist) {
        this.toolAllowlist = toolAllowlist;
    }

    public Integer getBudget() {
        return budget;
    }

    public void setBudget(Integer budget) {
        this.budget = budget;
    }

    public String getContextPolicy() {
        return contextPolicy;
    }

    public void setContextPolicy(String contextPolicy) {
        this.contextPolicy = contextPolicy;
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

    public String getBaseRef() {
        return baseRef;
    }

    public void setBaseRef(String baseRef) {
        this.baseRef = baseRef;
    }

    public List<String> getConstraints() {
        return constraints;
    }

    public void setConstraints(List<String> constraints) {
        this.constraints = constraints;
    }

    public List<String> getReferences() {
        return references;
    }

    public void setReferences(List<String> references) {
        this.references = references;
    }
}