package com.verbot.notification.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.PageResult;
import com.verbot.notification.dto.response.NotificationItem;
import com.verbot.notification.dto.response.NotificationReadAllData;
import com.verbot.notification.dto.response.NotificationReadData;
import com.verbot.notification.dto.response.UnreadCountData;
import com.verbot.notification.service.NotificationService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 通知模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第十节严格一致。
 *
 * <p>鉴权：需登录；越权访问他人通知返回 40401。</p>
 *
 * <p>路由顺序说明：{@code /read-all} 与 {@code /unread-count} 为固定段，须先于
 * {@code /{notification_id}/read} 之前声明，避免被路径变量误匹配。</p>
 */
@RestController
@RequestMapping("/api/v1/notifications")
public class NotificationController {

    private final NotificationService notificationService;

    public NotificationController(NotificationService notificationService) {
        this.notificationService = notificationService;
    }

    /** GET /api/v1/notifications —— 通知列表（分页，可按 type / is_read 过滤）。 */
    @GetMapping
    public ApiResponse<PageResult<NotificationItem>> list(
            @RequestParam(value = "page", defaultValue = "1") int page,
            @RequestParam(value = "size", defaultValue = "20") int size,
            @RequestParam(value = "type", required = false) String type,
            @RequestParam(value = "is_read", required = false) Boolean isRead) {
        return ApiResponse.ok(notificationService.list(page, size, type, isRead));
    }

    /** PUT /api/v1/notifications/read-all —— 全部标记已读。 */
    @PutMapping("/read-all")
    public ApiResponse<NotificationReadAllData> markAllRead() {
        return ApiResponse.ok(notificationService.markAllRead());
    }

    /** GET /api/v1/notifications/unread-count —— 未读数量。 */
    @GetMapping("/unread-count")
    public ApiResponse<UnreadCountData> unreadCount() {
        return ApiResponse.ok(notificationService.unreadCount());
    }

    /** PUT /api/v1/notifications/{notification_id}/read —— 标记单条已读。 */
    @PutMapping("/{notification_id}/read")
    public ApiResponse<NotificationReadData> markRead(@PathVariable("notification_id") long notificationId) {
        return ApiResponse.ok(notificationService.markRead(notificationId));
    }
}
