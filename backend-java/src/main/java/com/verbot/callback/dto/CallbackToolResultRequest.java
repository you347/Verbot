package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/**
 * 回调工具结果账本请求体（P6/A1）。
 *
 * <p>用途：{@code POST /api/v1/callback/tasks/{task_id}/tool-results}，Python 每执行完一个
 * 工具回调一次，由 Java 把【折叠前的完整正文】写入 {@code tool_result_events}（只追加）。</p>
 *
 * <p>为什么需要它：P6/C1 的上下文折叠只作用于「喂给模型的那一份」，折叠掉的中段是
 * 不可逆丢弃。CLC 的负债闭环要求「压缩即负债、负债可偿还」，偿还的前提是原文另有归属。
 * {@code task_steps.output_result} 不能当正文容器——它只存 {@code result.message} 摘要，
 * 且被前端 {@code ToolCallCard} 直接渲染、同时承担「成功结果」与「失败原因」两种语义。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackToolResultRequest}（P6/A1 新增）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code step_order} / {@code run_id} /
 * {@code tool_call_id} / {@code char_count} / {@code source_truncated} / {@code duration_ms}），
 * 由 {@code spring.jackson.property-naming-strategy: SNAKE_CASE} 保证。</p>
 *
 * <p>幂等：{@code request_id} 与唯一键 {@code (task_id, run_id, step_order, tool_call_id)}
 * 两道防线语义互补——前者拦住同一逻辑回调的重试投递，后者兜住并发/跨进程重复投递，
 * 四列全部 NOT NULL（缺 {@code run_id} 用空串），否则 MySQL 唯一索引不判重。</p>
 */
public class CallbackToolResultRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 按 {@code callback_dedup} 去重。 */
    private String requestId;

    /** 运行 ID（可选）：绑定 {@code task_runs.run_id}；缺省时 Java 按空串入账（唯一键不能含 NULL）。 */
    private String runId;

    /** 步骤序号（从 1 开始，与 {@code task_steps.step_order} 同口径）。 */
    @NotNull(message = "不能为空")
    private Integer stepOrder;

    /** 工具编码（如 {@code file_read} / {@code web_scrape} / {@code shell_exec}）。 */
    @NotBlank(message = "不能为空")
    private String tool;

    /**
     * LLM {@code tool_calls} 调用 ID：与 {@code (task_id, run_id, step_order)} 共同构成
     * 「一次工具执行」的真身份（唯一键第四维），故必填——续跑同一 run 时 {@code step_order}
     * 会从 1 重新计数，少了这一维后续跑的正文会被当成重复而静默丢弃。
     */
    @NotBlank(message = "不能为空")
    private String toolCallId;

    /** 结果状态：仅接受 {@code done} / {@code error}（工具未执行的两条拒绝路径不入账）。 */
    @NotBlank(message = "不能为空")
    private String status;

    /** 结果摘要（{@code ToolResult.message}），与正文分列，不混用。 */
    private String message;

    /** 折叠前的完整正文（Python 侧未经折叠的 {@code ToolResult} 序列化文本）。 */
    private String content;

    /** 原文总字符数（截断前）；缺省时 Java 按实际收到的正文长度落库。 */
    private Integer charCount;

    /** 工具侧是否已先行截断（{@code ToolResult.truncated}，如 {@code file_read_max_chars}）。 */
    private Boolean sourceTruncated;

    /** 工具执行耗时（毫秒）。 */
    private Integer durationMs;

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

    public Boolean getSourceTruncated() {
        return sourceTruncated;
    }

    public void setSourceTruncated(Boolean sourceTruncated) {
        this.sourceTruncated = sourceTruncated;
    }

    public Integer getDurationMs() {
        return durationMs;
    }

    public void setDurationMs(Integer durationMs) {
        this.durationMs = durationMs;
    }
}
