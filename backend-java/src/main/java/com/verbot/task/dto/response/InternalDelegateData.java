package com.verbot.task.dto.response;

import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.task.dto.DelegateWriteScope;

import java.util.List;

/**
 * 内部 delegate 响应数据（WB-8 / L1-C3），对应
 * {@code java-api.yaml#InternalDelegateData}。
 *
 * <p>成功：{@code accepted=true}，{@code task_id + agent_run_id(=task_runs.run_id)}
 * 指向新建的子任务/子 run；{@code agent_config} 供 Python 用现有单子任务 worker 执行
 * （与 {@code SupervisorTaskPayload.agent_configs} 同形，<b>不含任何密钥</b>——
 * 每 Agent 的 api_key 不在 AgentConfigPayload 内，Python 运行时使用环境变量密钥）。</p>
 *
 * <p>拒绝：{@code accepted=false + reason_code}（HTTP 200，与既有 callback 风格一致），
 * 不创建任何行；{@code reason} 为可读说明（不含密钥/堆栈）。</p>
 */
public class InternalDelegateData {

    private boolean accepted;

    /** 子任务 id（仅 accepted=true）。 */
    private Long taskId;

    /** 子 run id（= task_runs.run_id，D1；仅 accepted=true）。 */
    private String agentRunId;

    /** created（成功）/ rejected（拒绝）。 */
    private String status;

    /** 拒绝原因码（仅 accepted=false）。 */
    private String reasonCode;

    /** 可读拒绝说明（仅 accepted=false）。 */
    private String reason;

    private Long parentTaskId;

    private Long agentId;

    private String role;

    private String commandMode;

    private String contextPolicy;

    /** 子任务实际输入（description + 约束 + 引用；Python 原样作为 worker prompt）。 */
    private String inputText;

    private String workspacePath;

    private String sessionId;

    /** 子任务实际 token 预算（null = 父不限且请求未指定）。WB-13：父有预算时按父剩余封顶下发。 */
    private Integer budget;

    /** 审计用：有效工具集（父 mandate ∩ 子 agent 技能 ∩ allowlist，已排序）。 */
    private List<String> effectiveTools;

    /**
     * 子 run 生效权限模式（WB-10）：请求模式归一后的值（{@code auto} → {@code workspace_write}）；
     * null = 请求未指定，执行侧按父模式（只收紧）。
     */
    private String permissionMode;

    /**
     * 工作区隔离（WB-11 / D6 additive）：shared|worktree，缺省回显 shared。
     * worktree 的实际目录/分支由 Python 创建并通过 D4 结果返回，Java 不落库。
     */
    private String isolation;

    /** 写作用域回显（WB-11；null = 请求未声明）。 */
    private DelegateWriteScope writeScope;

    /** worktree 基线 revision 回显（WB-11；null = 未指定，执行侧默认 HEAD）。 */
    private String baseRef;

    /**
     * 子任务实际签发的收窄 Mandate（WB-10 / D7）：供 Python 在执行子 run 前复核
     * 「工具集非空 / 无通配 / 工作区一致」，双保险；不含密钥。
     */
    private Mandate mandate;

    /** 子 Mandate 的最小引用视图（id/版本/工具集/工作区），不暴露撤销等管理字段。 */
    public static class Mandate {

        private Long mandateId;

        private String policyVersion;

        private List<String> allowedTools;

        private String workspacePath;

        public Mandate() {
        }

        public Mandate(Long mandateId, String policyVersion, List<String> allowedTools,
                       String workspacePath) {
            this.mandateId = mandateId;
            this.policyVersion = policyVersion;
            this.allowedTools = allowedTools;
            this.workspacePath = workspacePath;
        }

        public Long getMandateId() {
            return mandateId;
        }

        public void setMandateId(Long mandateId) {
            this.mandateId = mandateId;
        }

        public String getPolicyVersion() {
            return policyVersion;
        }

        public void setPolicyVersion(String policyVersion) {
            this.policyVersion = policyVersion;
        }

        public List<String> getAllowedTools() {
            return allowedTools;
        }

        public void setAllowedTools(List<String> allowedTools) {
            this.allowedTools = allowedTools;
        }

        public String getWorkspacePath() {
            return workspacePath;
        }

        public void setWorkspacePath(String workspacePath) {
            this.workspacePath = workspacePath;
        }
    }

    /** 子 Agent 完整配置（不含密钥；仅 accepted=true）。 */
    private AgentConfigPayload agentConfig;

    public boolean isAccepted() {
        return accepted;
    }

    public void setAccepted(boolean accepted) {
        this.accepted = accepted;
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

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public void setReasonCode(String reasonCode) {
        this.reasonCode = reasonCode;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getRole() {
        return role;
    }

    public void setRole(String role) {
        this.role = role;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public String getContextPolicy() {
        return contextPolicy;
    }

    public void setContextPolicy(String contextPolicy) {
        this.contextPolicy = contextPolicy;
    }

    public String getInputText() {
        return inputText;
    }

    public void setInputText(String inputText) {
        this.inputText = inputText;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public Integer getBudget() {
        return budget;
    }

    public void setBudget(Integer budget) {
        this.budget = budget;
    }

    public List<String> getEffectiveTools() {
        return effectiveTools;
    }

    public void setEffectiveTools(List<String> effectiveTools) {
        this.effectiveTools = effectiveTools;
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

    public Mandate getMandate() {
        return mandate;
    }

    public void setMandate(Mandate mandate) {
        this.mandate = mandate;
    }

    public AgentConfigPayload getAgentConfig() {
        return agentConfig;
    }

    public void setAgentConfig(AgentConfigPayload agentConfig) {
        this.agentConfig = agentConfig;
    }
}