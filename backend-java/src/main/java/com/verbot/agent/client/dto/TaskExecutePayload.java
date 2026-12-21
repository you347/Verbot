package com.verbot.agent.client.dto;

import com.verbot.task.dto.Attachment;

import java.util.List;

/**
 * 任务执行请求体，对应 {@code python-internal.yaml#TaskExecuteRequest}。
 *
 * <p>说明：{@link #userId} 在契约（python-internal.yaml）中尚未列入，但 Python 侧
 * {@code TaskExecuteRequest} 已将其设为必填（用于写 Redis 键与回调落库）。
 * 依据 T4 卡「已知陷阱 7」与 ADR §5 边界铁律 3，本请求体一律携带 {@code user_id}。</p>
 */
public class TaskExecutePayload {

    private Long taskId;

    /**
     * 父任务 ID（R-10 契约 additive）：仅子任务下发时携带，值为 {@code tasks.parent_task_id}。
     *
     * <p>顶层任务为 {@code null}（旧请求行为不变）。Java 只下发「已存在、未删除、
     * 自身为顶层任务（深度 ≤2）」的父 ID，不自造父 ID。Python R-10P 接入前可忽略该字段。</p>
     */
    private Long parentTaskId;

    private Long agentId;

    private Long userId;

    /** 会话标识（P4.5 §7.1）：Python 以它作为主任务图的 {@code thread_id}。 */
    private String sessionId;

    private AgentConfigPayload agentConfig;

    private String inputText;

    /** 任务附件（type=file 携带 path；type=skill/output 携带 id），由 Python 注入执行上下文。 */
    private List<Attachment> attachments;

    private String commandMode;

    private String workspacePath;

    /** LA-13：分组全部关联文件夹（主文件夹在首位；缺省回退 [workspace_path]）。 */
    private List<String> workspacePaths;

    /** token 预算（null = 不限制）。Python 每轮累计，达 80% 提示、达 100% 停止。 */
    private Integer tokenBudget;

    /** 运行 ID（P5/V2）：对应 {@code task_runs.run_id}，Python 回调/心跳必须原样带回。 */
    private String runId;

    /** 任务授权（P5/V3）：Python 执行前校验未撤销且 workspace_path 一致（V3-P）。 */
    private TaskMandatePayload mandate;

    /**
     * WB-15 C1：团队成员的权限模式（计划快照下发）。Python 策略层与父全局模式取 min
     * （只收紧）；null = 沿用父/全局模式（旧路径不设置该字段，行为不变）。
     */
    private String permissionMode;

    /** WB-15 C1：审批面板/回执归属任务（团队成员=父任务 id）；null = 本任务。 */
    private Long approvalTaskId;

    /** LA-1：任务重试次数（tasks.retry_count；用于 retry_after_failure 学习信号）。 */
    private Integer retryCount;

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

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public AgentConfigPayload getAgentConfig() {
        return agentConfig;
    }

    public void setAgentConfig(AgentConfigPayload agentConfig) {
        this.agentConfig = agentConfig;
    }

    public String getInputText() {
        return inputText;
    }

    public void setInputText(String inputText) {
        this.inputText = inputText;
    }

    public List<Attachment> getAttachments() {
        return attachments;
    }

    public void setAttachments(List<Attachment> attachments) {
        this.attachments = attachments;
    }

    public String getCommandMode() {
        return commandMode;
    }

    public void setCommandMode(String commandMode) {
        this.commandMode = commandMode;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public List<String> getWorkspacePaths() {
        return workspacePaths;
    }

    public void setWorkspacePaths(List<String> workspacePaths) {
        this.workspacePaths = workspacePaths;
    }

    public Integer getTokenBudget() {
        return tokenBudget;
    }

    public void setTokenBudget(Integer tokenBudget) {
        this.tokenBudget = tokenBudget;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public TaskMandatePayload getMandate() {
        return mandate;
    }

    public void setMandate(TaskMandatePayload mandate) {
        this.mandate = mandate;
    }

    public String getPermissionMode() {
        return permissionMode;
    }

    public void setPermissionMode(String permissionMode) {
        this.permissionMode = permissionMode;
    }

    public Long getApprovalTaskId() {
        return approvalTaskId;
    }

    public void setApprovalTaskId(Long approvalTaskId) {
        this.approvalTaskId = approvalTaskId;
    }

    public Integer getRetryCount() {
        return retryCount;
    }

    public void setRetryCount(Integer retryCount) {
        this.retryCount = retryCount;
    }
}