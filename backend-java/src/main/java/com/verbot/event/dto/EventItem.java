package com.verbot.event.dto;

import com.fasterxml.jackson.annotation.JsonPropertyOrder;

import java.time.LocalDateTime;

/**
 * canonical 事件行（WB-3c · W-D8 只读查询）。
 *
 * <p>对应 {@code contracts/openapi/java-api.yaml#EventItem}。字段顺序与卡面 §2.2 一致：
 * {@code event_id/stream_id/seq/type/actor/task_id/session_id/run_id/agent_id/
 * correlation_id/occurred_at/payload}；类内保持 camelCase，对外由 Jackson 全局
 * snake_case 输出。</p>
 *
 * <p>只用于读：本类不参与写入、不写回业务表。{@code seq} 即 {@code task_events.stream_seq}
 * （导出 JSONL 中的 {@code seq} 同义），是单 stream 内的回放顺序；跨 stream 不承诺全序。</p>
 */
@JsonPropertyOrder({"eventId", "streamId", "seq", "type", "actor", "taskId", "sessionId",
        "runId", "agentId", "correlationId", "occurredAt", "payload"})
public class EventItem {

    /** 幂等键 evt-&lt;32hex&gt;；可重复发生的运营事件为 null。 */
    private String eventId;

    /** 事件流：session:{session_id} / task:{task_id}。 */
    private String streamId;

    /** per-stream 单调序号（canonical 行非空）；本页内严格递增。 */
    private Long seq;

    /** 事件类型（contracts/events/canonical-events.yaml 已登记）。 */
    private String type;

    /** 上报方：python/java/user/system/... */
    private String actor;

    /** 任务 ID（事件必须 task-scoped）。 */
    private Long taskId;

    /** 会话 ID；legacy 任务无会话时为 null。 */
    private String sessionId;

    /** 运行 ID（可空）。 */
    private String runId;

    /** 执行 Agent（Java 反查写入，可空）。 */
    private Long agentId;

    /** 关联 ID：run_id/request_id/card_id/client_message_id（可空）。 */
    private String correlationId;

    /** 产生方时间（DB 本地时间 Asia/Shanghai，毫秒精度，可空）；排序一律用 seq。 */
    private LocalDateTime occurredAt;

    /** 事件类型专属字段（解析后的 JSON；解析失败时降级为原文字符串，不丢事件）。 */
    private Object payload;

    public String getEventId() {
        return eventId;
    }

    public void setEventId(String eventId) {
        this.eventId = eventId;
    }

    public String getStreamId() {
        return streamId;
    }

    public void setStreamId(String streamId) {
        this.streamId = streamId;
    }

    public Long getSeq() {
        return seq;
    }

    public void setSeq(Long seq) {
        this.seq = seq;
    }

    public String getType() {
        return type;
    }

    public void setType(String type) {
        this.type = type;
    }

    public String getActor() {
        return actor;
    }

    public void setActor(String actor) {
        this.actor = actor;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public String getCorrelationId() {
        return correlationId;
    }

    public void setCorrelationId(String correlationId) {
        this.correlationId = correlationId;
    }

    public LocalDateTime getOccurredAt() {
        return occurredAt;
    }

    public void setOccurredAt(LocalDateTime occurredAt) {
        this.occurredAt = occurredAt;
    }

    public Object getPayload() {
        return payload;
    }

    public void setPayload(Object payload) {
        this.payload = payload;
    }
}