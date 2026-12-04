package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;

import java.time.LocalDateTime;

/**
 * 回调任务状态请求体。
 *
 * <p>用途：{@code PUT /api/v1/callback/tasks/{task_id}/status}，Python 在执行/规划/等待输入/
 * 完成/失败/重试/取消时回调，由 Java 更新 {@code tasks} 表状态字段。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackTaskStatusRequest}（G0-3 补齐，第十五节表 24）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code result_summary} /
 * {@code error_message} / {@code retry_count} / {@code started_at} / {@code completed_at}）。</p>
 */
public class CallbackTaskStatusRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 侧按它去重——
     * 重复投递同一 request_id 只落库一次（P2/T22，见 doc/电子规划/p2/P2落地设计.md §4.2）。 */
    private String requestId;

    /** 运行 ID（P5/V2，可选）：绑定 {@code task_runs.run_id}；旧版 Python 缺省时按旧行为只更新 tasks。 */
    private String runId;

    /** 任务状态：planning/executing/waiting_input/paused/done/error/retrying/cancelled。 */
    @NotBlank(message = "不能为空")
    private String status;

    /** 任务结果摘要（status=done 时填充）。 */
    private String resultSummary;

    /** 错误信息（status=error 时填充）。 */
    private String errorMessage;

    /** 重试次数。 */
    private Integer retryCount;

    /** 开始执行时间。 */
    private LocalDateTime startedAt;

    /** 完成/取消时间。 */
    private LocalDateTime completedAt;

    /** 是否因超出 token 预算而停止；为空表示不修改。 */
    private Boolean budgetExceeded;

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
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

    public Integer getRetryCount() {
        return retryCount;
    }

    public void setRetryCount(Integer retryCount) {
        this.retryCount = retryCount;
    }

    public LocalDateTime getStartedAt() {
        return startedAt;
    }

    public void setStartedAt(LocalDateTime startedAt) {
        this.startedAt = startedAt;
    }

    public LocalDateTime getCompletedAt() {
        return completedAt;
    }

    public void setCompletedAt(LocalDateTime completedAt) {
        this.completedAt = completedAt;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Boolean getBudgetExceeded() {
        return budgetExceeded;
    }

    public void setBudgetExceeded(Boolean budgetExceeded) {
        this.budgetExceeded = budgetExceeded;
    }
}