package com.verbot.notification.dto.response;

import java.time.LocalDateTime;

/**
 * 标记单条通知已读响应 data（契约 java-api.yaml 10.2）：{@code id / is_read / read_at}。
 */
public class NotificationReadData {

    private Long id;

    private Boolean isRead;

    private LocalDateTime readAt;

    public NotificationReadData() {
    }

    public NotificationReadData(Long id, Boolean isRead, LocalDateTime readAt) {
        this.id = id;
        this.isRead = isRead;
        this.readAt = readAt;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Boolean getIsRead() {
        return isRead;
    }

    public void setIsRead(Boolean isRead) {
        this.isRead = isRead;
    }

    public LocalDateTime getReadAt() {
        return readAt;
    }

    public void setReadAt(LocalDateTime readAt) {
        this.readAt = readAt;
    }
}
