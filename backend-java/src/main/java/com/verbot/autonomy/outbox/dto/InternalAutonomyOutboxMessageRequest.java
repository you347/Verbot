package com.verbot.autonomy.outbox.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Positive;
import jakarta.validation.constraints.Size;

import java.time.LocalDateTime;

/**
 * 内部入队请求（{@code InternalAutonomyOutboxMessageRequest}）。
 *
 * <p>{@code dedupe_key} 由生产者提供（64 位小写十六进制；UNIQUE），重复入队返回已有行；
 * {@code title/body} 为用户可见内容，正文只留 {@code agent_outbox.body}，不入事件/日志。</p>
 */
public class InternalAutonomyOutboxMessageRequest {

    @NotNull(message = "user_id 不能为空")
    @Positive(message = "user_id 必须为正整数")
    private Long userId;

    @NotBlank(message = "channel 不能为空")
    @Size(max = 16, message = "channel 长度不能超过 16 个字符")
    private String channel;

    @Size(max = 8, message = "priority 长度不能超过 8 个字符")
    private String priority;

    @NotBlank(message = "title 不能为空")
    @Size(max = 255, message = "title 长度不能超过 255 个字符")
    private String title;

    private String body;

    @NotBlank(message = "dedupe_key 不能为空")
    @Size(max = 64, message = "dedupe_key 长度不能超过 64 个字符")
    private String dedupeKey;

    /** 下一次尝试时间（缺省=当前时间）。 */
    private LocalDateTime nextAttemptAt;

    /** 过期时间（到期后不再投递）。 */
    private LocalDateTime expiresAt;

    @Positive(message = "related_task_id 必须为正整数")
    private Long relatedTaskId;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getChannel() {
        return channel;
    }

    public void setChannel(String channel) {
        this.channel = channel;
    }

    public String getPriority() {
        return priority;
    }

    public void setPriority(String priority) {
        this.priority = priority;
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getBody() {
        return body;
    }

    public void setBody(String body) {
        this.body = body;
    }

    public String getDedupeKey() {
        return dedupeKey;
    }

    public void setDedupeKey(String dedupeKey) {
        this.dedupeKey = dedupeKey;
    }

    public LocalDateTime getNextAttemptAt() {
        return nextAttemptAt;
    }

    public void setNextAttemptAt(LocalDateTime nextAttemptAt) {
        this.nextAttemptAt = nextAttemptAt;
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
    }

    public Long getRelatedTaskId() {
        return relatedTaskId;
    }

    public void setRelatedTaskId(Long relatedTaskId) {
        this.relatedTaskId = relatedTaskId;
    }
}