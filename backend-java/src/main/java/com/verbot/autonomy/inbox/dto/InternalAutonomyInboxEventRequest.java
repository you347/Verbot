package com.verbot.autonomy.inbox.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 内部写入 inbox 事件请求（{@code InternalAutonomyInboxEventRequest}）。
 *
 * <p>{@code dedupe_key} 由 Java 计算（{@code sha256(event_type|source|source_id|user_id)}），
 * 请求不携带。{@code source_id} 必填但允许空串（迁移口径：空串而非 NULL，保证去重键稳定）。</p>
 */
public class InternalAutonomyInboxEventRequest {

    @NotNull(message = "user_id 不能为空")
    @Positive(message = "user_id 必须为正整数")
    private Long userId;

    @Positive(message = "goal_id 必须为正整数")
    private Long goalId;

    @NotBlank(message = "event_type 不能为空")
    @Size(max = 64, message = "event_type 长度不能超过 64 个字符")
    private String eventType;

    @NotBlank(message = "source 不能为空")
    @Size(max = 64, message = "source 长度不能超过 64 个字符")
    private String source;

    @NotNull(message = "source_id 不能为空（空串而非省略）")
    @Size(max = 128, message = "source_id 长度不能超过 128 个字符")
    private String sourceId;

    private Map<String, Object> payloadJson;

    private LocalDateTime availableAt;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getGoalId() {
        return goalId;
    }

    public void setGoalId(Long goalId) {
        this.goalId = goalId;
    }

    public String getEventType() {
        return eventType;
    }

    public void setEventType(String eventType) {
        this.eventType = eventType;
    }

    public String getSource() {
        return source;
    }

    public void setSource(String source) {
        this.source = source;
    }

    public String getSourceId() {
        return sourceId;
    }

    public void setSourceId(String sourceId) {
        this.sourceId = sourceId;
    }

    public Map<String, Object> getPayloadJson() {
        return payloadJson;
    }

    public void setPayloadJson(Map<String, Object> payloadJson) {
        this.payloadJson = payloadJson;
    }

    public LocalDateTime getAvailableAt() {
        return availableAt;
    }

    public void setAvailableAt(LocalDateTime availableAt) {
        this.availableAt = availableAt;
    }
}