package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;

/**
 * 回调成本统计请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/usage}，采集 LLM / 通信 / 缓存用量后由 Python 回调，
 * Java 写入 {@code llm_usage} 表（M1-G）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackUsageRequest}（M1 新增）。仅 {@code model_name} 必填。</p>
 *
 * <p>关键语义（M1-G 已知陷阱①）：**模型未提供 usage 时 {@code is_estimated} 必须为 true，
 * 不得伪装为实测**。本服务对缺省的 {@code is_estimated} 采取保守默认（true），
 * 宁可信其估算，也不把「未知」当成「实测」。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case。</p>
 */
public class CallbackUsageRequest {

    /** 幂等键（可选）。 */
    private String requestId;

    /** 工作区 ID。 */
    private Long workspaceId;

    /** 用户 ID。 */
    private Long userId;

    /** Agent ID。 */
    private Long agentId;

    /** 关联任务 ID。 */
    private Long taskId;

    /** 模型名（必填）。 */
    @NotBlank(message = "不能为空")
    private String modelName;

    /** 输入 token 数。 */
    private Integer inputTokens;

    /** 输出 token 数。 */
    private Integer outputTokens;

    /** LLM 调用次数。 */
    private Integer llmCalls;

    /** 通信请求次数。 */
    private Integer commRequests;

    /** 缓存命中次数。 */
    private Integer cacheHits;

    /** 等待耗时（毫秒）。 */
    private Integer waitMs;

    /** 总耗时（毫秒）。 */
    private Integer durationMs;

    /** 是否成功。 */
    private Boolean success;

    /** 失败原因。 */
    private String failReason;

    /** 是否为估算值（模型未提供 usage 时必须为 true）。 */
    private Boolean isEstimated;

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public Long getWorkspaceId() {
        return workspaceId;
    }

    public void setWorkspaceId(Long workspaceId) {
        this.workspaceId = workspaceId;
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

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getModelName() {
        return modelName;
    }

    public void setModelName(String modelName) {
        this.modelName = modelName;
    }

    public Integer getInputTokens() {
        return inputTokens;
    }

    public void setInputTokens(Integer inputTokens) {
        this.inputTokens = inputTokens;
    }

    public Integer getOutputTokens() {
        return outputTokens;
    }

    public void setOutputTokens(Integer outputTokens) {
        this.outputTokens = outputTokens;
    }

    public Integer getLlmCalls() {
        return llmCalls;
    }

    public void setLlmCalls(Integer llmCalls) {
        this.llmCalls = llmCalls;
    }

    public Integer getCommRequests() {
        return commRequests;
    }

    public void setCommRequests(Integer commRequests) {
        this.commRequests = commRequests;
    }

    public Integer getCacheHits() {
        return cacheHits;
    }

    public void setCacheHits(Integer cacheHits) {
        this.cacheHits = cacheHits;
    }

    public Integer getWaitMs() {
        return waitMs;
    }

    public void setWaitMs(Integer waitMs) {
        this.waitMs = waitMs;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
    }

    public Boolean getSuccess() {
        return success;
    }

    public void setSuccess(Boolean success) {
        this.success = success;
    }

    public String getFailReason() {
        return failReason;
    }

    public void setFailReason(String failReason) {
        this.failReason = failReason;
    }

    public Boolean getIsEstimated() {
        return isEstimated;
    }

    public void setIsEstimated(Boolean isEstimated) {
        this.isEstimated = isEstimated;
    }
}