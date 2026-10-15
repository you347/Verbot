package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 回调任务步骤请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/tasks/{task_id}/steps}，Python 每执行一步回调，
 * 由 Java 写入 {@code task_steps} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackTaskStepRequest}（G0-3 补齐，第十五节表 24）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code step_order} / {@code tool_used} /
 * {@code input_params} / {@code output_result} / {@code duration_ms} / {@code started_at} /
 * {@code completed_at}）。</p>
 */
public class CallbackTaskStepRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 侧按它去重——
     * 重复投递同一 request_id 只落库一次（P2/T22，见 doc/电子规划/p2/P2落地设计.md §4.2）。 */
    private String requestId;

    /** 步骤序号（从 1 开始）。 */
    @NotNull(message = "不能为空")
    private Integer stepOrder;

    /** 步骤描述（Agent 规划生成）。 */
    @NotBlank(message = "不能为空")
    private String description;

    /** 使用的工具（如 file_search/web_search/shell_exec）。 */
    private String toolUsed;

    /** 工具输入参数。 */
    private Map<String, Object> inputParams;

    /** 执行结果。 */
    private String outputResult;

    /** 步骤状态：pending/executing/done/error/skipped。 */
    @NotBlank(message = "不能为空")
    private String status;

    /** 执行耗时（毫秒）。 */
    private Integer durationMs;

    /** 开始执行时间。 */
    private LocalDateTime startedAt;

    /** 完成时间。 */
    private LocalDateTime completedAt;

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public String getToolUsed() {
        return toolUsed;
    }

    public void setToolUsed(String toolUsed) {
        this.toolUsed = toolUsed;
    }

    public Map<String, Object> getInputParams() {
        return inputParams;
    }

    public void setInputParams(Map<String, Object> inputParams) {
        this.inputParams = inputParams;
    }

    public String getOutputResult() {
        return outputResult;
    }

    public void setOutputResult(String outputResult) {
        this.outputResult = outputResult;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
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
}