package com.verbot.callback.dto;

import com.fasterxml.jackson.annotation.JsonInclude;

import java.time.LocalDateTime;

/**
 * 工具结果账本片段读取响应体（CLC-R1 / R1-B），对应
 * {@code java-api.yaml#CallbackToolResultReadData.data}。
 *
 * <p>契约依据：{@code doc/电子规划/ag/design/CLC-R1-升级修复/02-工具账本水合与补账.md} §3.1。</p>
 *
 * <p>{@code content_slice} 只是本次切片，不是全文；{@code sha256} 对应落库的
 * {@code content}（可能已是前缀），不是原始工具输出。{@code total_chars} 为落库
 * {@code content} 的字符数，分页以它为分母；账本行本身被入账上限截断时
 * {@code ledger_truncated=true}，不得把前缀冒充全文。</p>
 *
 * <p>类级 {@code @JsonInclude(ALWAYS)}：全局配置为 {@code non_null}，但契约要求
 * {@code next_offset}（无更多时为 null）与 {@code sha256}（content 为空时为 null）
 * 显式出现。</p>
 */
@JsonInclude(JsonInclude.Include.ALWAYS)
public class CallbackToolResultReadData {

    /** 账本行 ID（tool_result_events.id）。 */
    private Long resultId;

    /** 所属任务 ID。 */
    private Long taskId;

    /** 运行 ID（无 run 时为空串）。 */
    private String runId;

    private Integer stepOrder;

    /** 来源工具编码（如 file_read / web_scrape）。 */
    private String tool;

    private String toolCallId;

    /** done / error。 */
    private String status;

    /** 本次切片（按字符边界截取，可能为空串）。 */
    private String contentSlice;

    /** 本次切片起始字符偏移。 */
    private Integer offset;

    /** 本次切片结束位置；无更多内容时为 null。 */
    private Integer nextOffset;

    /** 落库 content 的总字符数。 */
    private Integer totalChars;

    private Boolean hasMore;

    /** 落库 content 的 sha256；content 为空时为 null。 */
    private String sha256;

    /** true=账本行 content 已被入账上限截断。 */
    private Boolean ledgerTruncated;

    /** true=工具侧已先行截断。 */
    private Boolean sourceTruncated;

    private LocalDateTime createdAt;

    public CallbackToolResultReadData() {
    }

    public CallbackToolResultReadData(Long resultId, Long taskId, String runId, Integer stepOrder,
                                      String tool, String toolCallId, String status,
                                      String contentSlice, Integer offset, Integer nextOffset,
                                      Integer totalChars, Boolean hasMore, String sha256,
                                      Boolean ledgerTruncated, Boolean sourceTruncated,
                                      LocalDateTime createdAt) {
        this.resultId = resultId;
        this.taskId = taskId;
        this.runId = runId;
        this.stepOrder = stepOrder;
        this.tool = tool;
        this.toolCallId = toolCallId;
        this.status = status;
        this.contentSlice = contentSlice;
        this.offset = offset;
        this.nextOffset = nextOffset;
        this.totalChars = totalChars;
        this.hasMore = hasMore;
        this.sha256 = sha256;
        this.ledgerTruncated = ledgerTruncated;
        this.sourceTruncated = sourceTruncated;
        this.createdAt = createdAt;
    }

    public Long getResultId() {
        return resultId;
    }

    public void setResultId(Long resultId) {
        this.resultId = resultId;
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

    public String getContentSlice() {
        return contentSlice;
    }

    public void setContentSlice(String contentSlice) {
        this.contentSlice = contentSlice;
    }

    public Integer getOffset() {
        return offset;
    }

    public void setOffset(Integer offset) {
        this.offset = offset;
    }

    public Integer getNextOffset() {
        return nextOffset;
    }

    public void setNextOffset(Integer nextOffset) {
        this.nextOffset = nextOffset;
    }

    public Integer getTotalChars() {
        return totalChars;
    }

    public void setTotalChars(Integer totalChars) {
        this.totalChars = totalChars;
    }

    public Boolean getHasMore() {
        return hasMore;
    }

    public void setHasMore(Boolean hasMore) {
        this.hasMore = hasMore;
    }

    public String getSha256() {
        return sha256;
    }

    public void setSha256(String sha256) {
        this.sha256 = sha256;
    }

    public Boolean getLedgerTruncated() {
        return ledgerTruncated;
    }

    public void setLedgerTruncated(Boolean ledgerTruncated) {
        this.ledgerTruncated = ledgerTruncated;
    }

    public Boolean getSourceTruncated() {
        return sourceTruncated;
    }

    public void setSourceTruncated(Boolean sourceTruncated) {
        this.sourceTruncated = sourceTruncated;
    }

    public LocalDateTime getCreatedAt() {
        return createdAt;
    }

    public void setCreatedAt(LocalDateTime createdAt) {
        this.createdAt = createdAt;
    }
}
