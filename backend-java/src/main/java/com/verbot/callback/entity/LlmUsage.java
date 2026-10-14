package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * LLM / 通信 / 缓存成本统计实体，映射表 {@code llm_usage}（M1-G）。
 *
 * <p>用途：由 Python 回调（{@code POST /api/v1/callback/usage}）写入，供成本与效率统计。</p>
 *
 * <p>依据契约：{@code database/schema.sql} §8.5 {@code llm_usage} 表。</p>
 *
 * <p>关键语义：{@code is_estimated} 为 TINYINT，1=模型未提供 usage、本行数值为估算值
 * （**不得伪装成实测**）；{@code success} 为 TINYINT，1=成功 0=失败。</p>
 *
 * <p>命名说明：字段保持 camelCase，由 {@code map-underscore-to-camel-case} 映射列名。</p>
 */
@TableName("llm_usage")
public class LlmUsage {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long workspaceId;

    private Long userId;

    private Long agentId;

    private Long taskId;

    private String modelName;

    private Integer inputTokens;

    private Integer outputTokens;

    private Integer llmCalls;

    private Integer commRequests;

    private Integer cacheHits;

    private Integer waitMs;

    private Integer durationMs;

    /** TINYINT：true=成功 false=失败。 */
    private Boolean success;

    private String failReason;

    /** TINYINT：true=估算值（模型未提供 usage）。 */
    private Boolean isEstimated;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }

    public LocalDateTime getUpdatedAt() {
        return updatedAt;
    }

    public void setUpdatedAt(LocalDateTime updatedAt) {
        this.updatedAt = updatedAt;
    }
}