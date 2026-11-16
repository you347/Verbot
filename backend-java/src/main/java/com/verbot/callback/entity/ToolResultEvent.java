package com.verbot.callback.entity;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import java.time.LocalDateTime;

/**
 * 工具结果账本实体，映射表 {@code tool_result_events}（P6/A1）。
 *
 * <p>用途：由 Python 回调（{@code POST /api/v1/callback/tasks/{task_id}/tool-results}）写入，
 * 保存【折叠前】的完整工具结果正文，作为 P6/C1 上下文折叠的可回溯依据。</p>
 *
 * <p>只追加语义：本实体只有 INSERT 路径。没有 {@code updatedAt} 字段是刻意的——
 * append-only 表带 {@code updated_at} 会误导出「行可改」；{@code schema.sql} 的契约测试
 * （{@code tests/test_session_contract.py::test_tool_result_events_ledger_contract}）也钉住了这一点。
 * 唯一例外是 retention 清理（{@link com.verbot.callback.service.ToolResultLedgerRetitioner}）
 * 按时间分批删除历史行。</p>
 *
 * <p>依据契约：{@code database/schema.sql} tool_result_events 表。</p>
 */
@TableName("tool_result_events")
public class ToolResultEvent {

    @TableId(type = IdType.AUTO)
    private Long id;

    private Long taskId;

    /** {@code task_runs.run_id}；无 run 流程或超长 run_id 为空串（唯一键四列都不能是 NULL）。 */
    private String runId;

    private Integer stepOrder;

    private String tool;

    /** LLM {@code tool_calls} 调用 ID：唯一键第四维，续跑同 run 时靠它区分重放的 step_order。 */
    private String toolCallId;

    /** done/error。 */
    private String status;

    /** 结果摘要（{@code ToolResult.message}）。 */
    private String message;

    /** 折叠前的完整正文；超入账上限时存前 N 字符并置 {@link #ledgerTruncated}。 */
    private String content;

    /** 原文总字符数（截断前）。 */
    private Integer charCount;

    /** 1=本行 {@link #content} 被入账上限截断过。 */
    private Integer ledgerTruncated;

    /** 1=工具侧先行截断（{@code ToolResult.truncated}）。 */
    private Integer sourceTruncated;

    /** 本次上报正文的 sha256（服务端计算，不采信客户端值）。 */
    private String sha256;

    private Integer durationMs;

    private LocalDateTime createdAt;

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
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

    public String getTool() {
        return tool;
    }

    public void setTool(String tool) {
        this.tool = tool;
    }

    public String getToolCallId() {
        return toolCallId;
    }

    public void setToolCallId(String toolCallId) {
        this.toolCallId = toolCallId;
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
    }

    public String getMessage() {
        return message;
    }

    public void setMessage(String message) {
        this.message = message;
    }

    public String getContent() {
        return content;
    }

    public void setContent(String content) {
        this.content = content;
    }

    public Integer getCharCount() {
        return charCount;
    }

    public void setCharCount(Integer charCount) {
        this.charCount = charCount;
    }

    public Integer getLedgerTruncated() {
        return ledgerTruncated;
    }

    public void setLedgerTruncated(Integer ledgerTruncated) {
        this.ledgerTruncated = ledgerTruncated;
    }

    public Integer getSourceTruncated() {
        return sourceTruncated;
    }

    public void setSourceTruncated(Integer sourceTruncated) {
        this.sourceTruncated = sourceTruncated;
    }

    public String getSha256() {
        return sha256;
    }

    public void setSha256(String sha256) {
        this.sha256 = sha256;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
