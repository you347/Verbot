package com.verbot.event.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.time.OffsetDateTime;
import java.util.Map;

/**
 * 单条 canonical 事件（{@code POST /api/v1/callback/events} 数组元素，WB-3b · AG-6）。
 *
 * <p>字段 snake_case 由全局 {@code spring.jackson.property-naming-strategy: SNAKE_CASE}
 * 保证。{@code event_id} 与 {@code semantic_key} 二选一：</p>
 * <ul>
 *   <li>带 {@code event_id}（{@code evt-} + 32 hex）：直接作为幂等键；</li>
 *   <li>不带 {@code event_id}：必须带跨重试稳定的 {@code semantic_key}，Java 按
 *       {@code evt-<sha256(producer|event_type|semantic_key) 前 32hex>} 生成。</li>
 * </ul>
 *
 * <p>{@code session_id/user_id/agent_id/stream_id} <b>刻意不开放入参</b>：Java 按
 * {@code task_id} 反查 tasks 推导（AG-6 §3.1：不采信 Python 自报）。</p>
 */
public class CallbackEventItem {

    /** 幂等键（可选）；格式 {@code evt-<32 位小写 hex>}。 */
    private String eventId;

    /** 稳定语义键（event_id 缺省时必填）：如 {@code permission:42:req-1:decided}。 */
    private String semanticKey;

    /** 事件类型（必须是 canonical-events.yaml 已登记类型）。 */
    @NotBlank(message = "不能为空")
    private String eventType;

    /** payload schema 主版本：新事件必须为 1（缺省按 1 处理）。 */
    private Integer schemaVersion;

    /** 任务 ID（D2：canonical 事件必须 task-scoped，NOT NULL）。 */
    @NotNull(message = "不能为空")
    private Long taskId;

    /** 运行 ID（可选，≤36 字符）。 */
    private String runId;

    /** 关联 ID（可选，≤64 字符）：run_id/request_id/card_id/client_message_id。 */
    private String correlationId;

    /** 产生方 actor（可选，缺省 python）：user/agent/python/java/system/scheduler/watchdog。 */
    private String actor;

    /** 产生方时间（可选，ISO8601 带 offset）；排序仍用 stream_seq，不用本字段。 */
    private OffsetDateTime occurredAt;

    /** 事件 payload（只存引用/长度/哈希/枚举；单事件序列化后 ≤16KB）。 */
    private Map<String, Object> payload;

    public String getEventId() {
        return eventId;
    }

    public void setEventId(String eventId) {
        this.eventId = eventId;
    }

    public String getSemanticKey() {
        return semanticKey;
    }

    public void setSemanticKey(String semanticKey) {
        this.semanticKey = semanticKey;
    }

    public String getEventType() {
        return eventType;
    }

    public void setEventType(String eventType) {
        this.eventType = eventType;
    }

    public Integer getSchemaVersion() {
        return schemaVersion;
    }

    public void setSchemaVersion(Integer schemaVersion) {
        this.schemaVersion = schemaVersion;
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

    public String getCorrelationId() {
        return correlationId;
    }

    public void setCorrelationId(String correlationId) {
        this.correlationId = correlationId;
    }

    public String getActor() {
        return actor;
    }

    public void setActor(String actor) {
        this.actor = actor;
    }

    public OffsetDateTime getOccurredAt() {
        return occurredAt;
    }

    public void setOccurredAt(OffsetDateTime occurredAt) {
        this.occurredAt = occurredAt;
    }

    public Map<String, Object> getPayload() {
        return payload;
    }

    public void setPayload(Map<String, Object> payload) {
        this.payload = payload;
    }
}