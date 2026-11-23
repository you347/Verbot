package com.verbot.task.dto.response;

/**
 * 既有 run 执行/查询响应（WB-15 内部端点，Python 团队 runner 轮询用）。
 *
 * <p>同一端点幂等：{@code state=pending} 首次调用会派发（{@code dispatched=true}），
 * 重复调用返回 {@code run_state=running/ended} 且不再派发；**不新建 run/task/mandate**。</p>
 */
public class InternalRunExecuteData {

    private Long taskId;

    private String runId;

    /** 请求合法（不做业务拒绝时恒为 true）。 */
    private Boolean accepted;

    /** 本次是否真的派发了 Python 执行。 */
    private Boolean dispatched;

    /** {@code pending/running/ended}。 */
    private String runState;

    /** {@code tasks.status} 当前投影。 */
    private String taskStatus;

    /** 业务拒绝码（如 run_not_found/run_ended/mandate_missing）。 */
    private String reasonCode;

    private String resultSummary;

    private String errorMessage;

    public InternalRunExecuteData() {
    }

    public InternalRunExecuteData(Long taskId, String runId, Boolean accepted,
                                  Boolean dispatched, String runState, String taskStatus,
                                  String reasonCode, String resultSummary,
                                  String errorMessage) {
        this.taskId = taskId;
        this.runId = runId;
        this.accepted = accepted;
        this.dispatched = dispatched;
        this.runState = runState;
        this.taskStatus = taskStatus;
        this.reasonCode = reasonCode;
        this.resultSummary = resultSummary;
        this.errorMessage = errorMessage;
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

    public Boolean getAccepted() {
        return accepted;
    }

    public void setAccepted(Boolean accepted) {
        this.accepted = accepted;
    }

    public Boolean getDispatched() {
        return dispatched;
    }

    public void setDispatched(Boolean dispatched) {
        this.dispatched = dispatched;
    }

    public String getRunState() {
        return runState;
    }

    public void setRunState(String runState) {
        this.runState = runState;
    }

    public String getTaskStatus() {
        return taskStatus;
    }

    public void setTaskStatus(String taskStatus) {
        this.taskStatus = taskStatus;
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public void setReasonCode(String reasonCode) {
        this.reasonCode = reasonCode;
    }

    public String getResultSummary() {
        return resultSummary;
    }

    public void setResultSummary(String resultSummary) {
        this.resultSummary = resultSummary;
    }

    public String getErrorMessage() {
        return errorMessage;
    }

    public void setErrorMessage(String errorMessage) {
        this.errorMessage = errorMessage;
    }
}