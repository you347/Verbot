package com.verbot.tool.ledger.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 工具执行账本实体：一次逻辑工具调用，映射表 {@code tool_executions}（C3-J · C3-C 契约）。
 *
 * <p><b>主键</b>：{@code execution_id} 为 Java 生成的 UUID（{@link IdType#INPUT}）；
 * Python 不直连本表，只经 {@code /api/v1/internal/tool-executions/**} 读写。</p>
 *
 * <p><b>隐私边界</b>：完整参数/命令/工具结果<b>不落本表</b>；只存 {@code args_hash}
 * 与脱敏 {@code args_preview}（≤512），正文留在 LangGraph checkpoint / tool_result_events。
 * 归属（user/agent）由 Java 从 {@code tasks} 行解析，本表不冗余存 user_id（迁移口径）。</p>
 *
 * <p>字段语义见 {@code database/migrations/2026-11-28_tool_ledger.sql} 与
 * {@code contracts/openapi/java-api.yaml} 的 {@code ToolExecution} schema。</p>
 */
@TableName("tool_executions")
public class ToolExecution {

    @TableId(type = IdType.INPUT)
    private String executionId;

    private String idempotencyKey;

    private Long taskId;

    private String runId;

    private Integer stepOrder;

    private String toolCallId;

    private String tool;

    private String argsHash;

    private String argsPreview;

    private String retryMode;

    private Integer maxAttempts;

    private String state;

    private Integer attemptCount;

    private String resultRef;

    private String errorClass;

    private String errorCode;

    private String errorMessage;

    private LocalDateTime createdAt;

    private LocalDateTime updatedAt;

    private LocalDateTime finishedAt;

    public String getExecutionId() {
        return executionId;
    }

    public void setExecutionId(String executionId) {
        this.executionId = executionId;
    }

    public String getIdempotencyKey() {
        return idempotencyKey;
    }

    public void setIdempotencyKey(String idempotencyKey) {
        this.idempotencyKey = idempotencyKey;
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

    public String getTool() {
        return tool;
    }

    public void setTool(String tool) {
        this.tool = tool;
    }

    public String getArgsHash() {
        return argsHash;
    }

    public void setArgsHash(String argsHash) {
        this.argsHash = argsHash;
    }

    public String getArgsPreview() {
        return argsPreview;
    }

    public void setArgsPreview(String argsPreview) {
        this.argsPreview = argsPreview;
    }

    public String getRetryMode() {
        return retryMode;
    }

    public void setRetryMode(String retryMode) {
        this.retryMode = retryMode;
    }

    public Integer getMaxAttempts() {
        return maxAttempts;
    }

    public void setMaxAttempts(Integer maxAttempts) {
        this.maxAttempts = maxAttempts;
    }

    public String getState() {
        return state;
    }

    public void setState(String state) {
        this.state = state;
    }

    public Integer getAttemptCount() {
        return attemptCount;
    }

    public void setAttemptCount(Integer attemptCount) {
        this.attemptCount = attemptCount;
    }

    public String getResultRef() {
        return resultRef;
    }

    public void setResultRef(String resultRef) {
        this.resultRef = resultRef;
    }

    public String getErrorClass() {
        return errorClass;
    }

    public void setErrorClass(String errorClass) {
        this.errorClass = errorClass;
    }

    public String getErrorCode() {
        return errorCode;
    }

    public void setErrorCode(String errorCode) {
        this.errorCode = errorCode;
    }

    public String getErrorMessage() {
        return errorMessage;
    }

    public void setErrorMessage(String errorMessage) {
        this.errorMessage = errorMessage;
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

    public LocalDateTime getFinishedAt() {
        return finishedAt;
    }

    public void setFinishedAt(LocalDateTime finishedAt) {
        this.finishedAt = finishedAt;
    }
}