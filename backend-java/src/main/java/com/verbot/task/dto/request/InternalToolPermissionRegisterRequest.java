package com.verbot.task.dto.request;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;

import java.util.Map;

/**
 * Python → Java 审批注册请求（V2-A1）。
 *
 * <p>{@code POST /api/v1/internal/tool-permissions}（X-Internal-Key）。Python 必须在
 * 发 WS {@code tool_permission_request} **之前**调用；Java 校验归属后按
 * {@code (approval_task_id, request_id)} 幂等写入 {@code requested}，重复注册返回首次结果，
 * 不覆盖 args_hash/policy_version。</p>
 */
public class InternalToolPermissionRegisterRequest {

    @NotBlank(message = "不能为空")
    private String requestId;

    /** 实际执行任务 ID（团队/委派时是子任务）。 */
    @NotNull(message = "不能为空")
    @Positive(message = "必须为正数")
    private Long taskId;

    /** 审批面板/回执归属任务 ID（通常为父任务或本任务）。 */
    @NotNull(message = "不能为空")
    @Positive(message = "必须为正数")
    private Long approvalTaskId;

    @NotNull(message = "不能为空")
    @Positive(message = "必须为正数")
    private Long userId;

    @NotNull(message = "不能为空")
    @Positive(message = "必须为正数")
    private Long agentId;

    /** 运行 ID（task_runs.run_id）；V2-A1 要求非空以绑定执行实例。 */
    @NotBlank(message = "不能为空")
    private String runId;

    @NotBlank(message = "不能为空")
    private String tool;

    private String risk;

    /** 工具入参快照（供断线补拉展示命令原文）。 */
    @NotNull(message = "不能为空")
    private Map<String, Object> args;

    @NotBlank(message = "不能为空")
    private String argsHash;

    @NotBlank(message = "不能为空")
    private String policyVersion;

    private String workspacePath;

    private String reason;

    /**
     * R-03P：拒绝/结束原因码（可选，additive）。
     *
     * <p>白名单：user/timeout/no_approver/unavailable/policy/no_context；缺省 null。
     * Python 在注册时已能确定原因（如 no_approver/policy）时携带；Java 自身只在
     * 用户拒绝时补 user、超时收敛时补 timeout（不覆盖已有值）。</p>
     */
    private String reasonCode;

    /** 等待秒数；超时按拒绝处理。 */
    @NotNull(message = "不能为空")
    @Min(value = 1, message = "必须 >= 1")
    @Max(value = 3600, message = "必须 <= 3600")
    private Integer expiresIn;

    private Integer stepOrder;

    private String toolCallId;

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public Long getApprovalTaskId() {
        return approvalTaskId;
    }

    public void setApprovalTaskId(Long approvalTaskId) {
        this.approvalTaskId = approvalTaskId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public String getTool() {
        return tool;
    }

    public void setTool(String tool) {
        this.tool = tool;
    }

    public String getRisk() {
        return risk;
    }

    public void setRisk(String risk) {
        this.risk = risk;
    }

    public Map<String, Object> getArgs() {
        return args;
    }

    public void setArgs(Map<String, Object> args) {
        this.args = args;
    }

    public String getArgsHash() {
        return argsHash;
    }

    public void setArgsHash(String argsHash) {
        this.argsHash = argsHash;
    }

    public String getPolicyVersion() {
        return policyVersion;
    }

    public void setPolicyVersion(String policyVersion) {
        this.policyVersion = policyVersion;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getReason() {
        return reason;
    }

    public void setReason(String reason) {
        this.reason = reason;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public void setReasonCode(String reasonCode) {
        this.reasonCode = reasonCode;
    }

    public Integer getExpiresIn() {
        return expiresIn;
    }

    public void setExpiresIn(Integer expiresIn) {
        this.expiresIn = expiresIn;
    }

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getToolCallId() {
        return toolCallId;
    }

    public void setToolCallId(String toolCallId) {
        this.toolCallId = toolCallId;
    }
}