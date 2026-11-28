package com.verbot.autonomy.outbox.dto;

import java.time.LocalDateTime;

/**
 * 内部回写投递成功请求（{@code InternalAutonomyOutboxMarkSentRequest}）。
 *
 * <p>{@code sent_at} 缺省=当前时间。</p>
 */
public class InternalAutonomyOutboxMarkSentRequest {

    private LocalDateTime sentAt;

    public LocalDateTime getSentAt() {
        return sentAt;
    }

    public void setSentAt(LocalDateTime sentAt) {
        this.sentAt = sentAt;
    }
}