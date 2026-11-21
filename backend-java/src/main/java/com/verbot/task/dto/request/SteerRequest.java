package com.verbot.task.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

import java.util.Map;

/**
 * 运行中插话（steer）请求体（{@code POST /api/v1/tasks/{task_id}/steer}）。
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml#TaskSteerRequest}（SE-0 契约冻结 / ADR D58，
 * 只增不改）。字段 camelCase，对外由全局 Jackson 映射为 snake_case
 * （{@code client_message_id} / {@code queue_id} / {@code version} / {@code payload}）。</p>
 *
 * <p>语义：</p>
 * <ul>
 *   <li>{@code clientMessageId} —— 客户端消息 ID，**幂等键**
 *       （Redis {@code steer:{task_id}:{client_message_id}} SETNX + TTL 7d，同 id 返回首次结果）；</li>
 *   <li>{@code queueId} —— outbox 队列项稳定 ID（非数组下标）；</li>
 *   <li>{@code version} —— 队列项版本（compareAndSet 防 flush/recall 竞态，Java 只转发）；</li>
 *   <li>{@code payload} —— 队列项全元数据快照（{@code text} 必填，其余字段原样透传 Python）。</li>
 * </ul>
 */
public class SteerRequest {

    /** 客户端消息 ID（幂等键，必填）。 */
    @NotBlank(message = "不能为空")
    private String clientMessageId;

    /** outbox 队列项稳定 ID（必填）。 */
    @NotBlank(message = "不能为空")
    private String queueId;

    /** 队列项版本（必填；Java 不做 CAS，只透传）。 */
    @NotNull(message = "不能为空")
    private Integer version;

    /** 队列项全元数据快照（{@code text} 必填，由 service 校验）。 */
    @NotNull(message = "不能为空")
    private Map<String, Object> payload;

    public String getClientMessageId() {
        return clientMessageId;
    }

    public void setClientMessageId(String clientMessageId) {
        this.clientMessageId = clientMessageId;
    }

    public String getQueueId() {
        return queueId;
    }

    public void setQueueId(String queueId) {
        this.queueId = queueId;
    }

    public Integer getVersion() {
        return version;
    }

    public void setVersion(Integer version) {
        this.version = version;
    }

    public Map<String, Object> getPayload() {
        return payload;
    }

    public void setPayload(Map<String, Object> payload) {
        this.payload = payload;
    }
}