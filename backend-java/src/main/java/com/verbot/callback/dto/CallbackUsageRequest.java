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

    /** 来源运行 ID（R-07：task_runs.run_id；可空，超长按 NULL 落库并 WARN）。 */
    private String runId;

    /** 请求稳定前缀 SHA-256（P0.3 A/B；未知 null，非法值按 null 落库）。 */
    private String prefixHash;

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

    /**
     * 供应商 prompt cache 命中输入 token（R-07）。
     *
     * <p>未知必须为 null（→ not_reported），<b>不得写 0</b>；与旧 {@code cache_hits}
     * 不是同一口径（后者保留旧语义，不回填、不混用）。</p>
     */
    private Integer cachedInputTokens;

    /** 供应商 prompt cache 写入输入 token（R-07；未知 null）。 */
    private Integer cacheCreationInputTokens;

    /** 缓存上报状态：reported/not_reported/unsupported（R-07；未知 null）。 */
    private String cacheReportStatus;

    /** 工具结果缓存命中次数（R-07 预留，H4 启用；未知 null）。 */
    private Integer toolCacheHits;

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

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public String getPrefixHash() {
        return prefixHash;
    }

    public void setPrefixHash(String prefixHash) {
        this.prefixHash = prefixHash;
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

    public Integer getCachedInputTokens() {
        return cachedInputTokens;
    }

    public void setCachedInputTokens(Integer cachedInputTokens) {
        this.cachedInputTokens = cachedInputTokens;
    }

    public Integer getCacheCreationInputTokens() {
        return cacheCreationInputTokens;
    }

    public void setCacheCreationInputTokens(Integer cacheCreationInputTokens) {
        this.cacheCreationInputTokens = cacheCreationInputTokens;
    }

    public String getCacheReportStatus() {
        return cacheReportStatus;
    }

    public void setCacheReportStatus(String cacheReportStatus) {
        this.cacheReportStatus = cacheReportStatus;
    }

    public Integer getToolCacheHits() {
        return toolCacheHits;
    }

    public void setToolCacheHits(Integer toolCacheHits) {
        this.toolCacheHits = toolCacheHits;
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