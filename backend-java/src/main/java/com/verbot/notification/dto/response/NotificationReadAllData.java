package com.verbot.notification.dto.response;

import java.time.LocalDateTime;

/**
 * 全部标记已读响应 data（契约 java-api.yaml 10.3）：{@code marked_count / read_at}。
 */
public class NotificationReadAllData {

    /** 本次标记为已读的通知数量。 */
    private Integer markedCount;

    /** 操作时间。 */
    private LocalDateTime readAt;

    public NotificationReadAllData() {
    }

    public NotificationReadAllData(Integer markedCount, LocalDateTime readAt) {
        this.markedCount = markedCount;
        this.readAt = readAt;
    }

    public Integer getMarkedCount() {
        return markedCount;
    }

    public void setMarkedCount(Integer markedCount) {
        this.markedCount = markedCount;
    }

    public LocalDateTime getReadAt() {
        return readAt;
    }

    public void setReadAt(LocalDateTime readAt) {
        this.readAt = readAt;
    }
}
