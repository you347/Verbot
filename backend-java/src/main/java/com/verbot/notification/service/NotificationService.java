package com.verbot.notification.service;

import com.verbot.common.api.PageResult;
import com.verbot.notification.dto.response.NotificationItem;
import com.verbot.notification.dto.response.NotificationReadAllData;
import com.verbot.notification.dto.response.NotificationReadData;
import com.verbot.notification.dto.response.UnreadCountData;

/**
 * 通知服务接口。
 *
 * <p>用途：通知查询、已读标记、未读计数，对应表 {@code notifications}。
 * 写入侧由 Python 回调 {@code POST /api/v1/callback/notifications} 完成，不属本模块。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十节（tag: notification）。</p>
 *
 * <p>隔离约束：一切查询/更新强制带 {@code user_id} 过滤。</p>
 */
public interface NotificationService {

    /** 分页查询通知列表（可按 type / is_read 过滤）。 */
    PageResult<NotificationItem> list(int page, int size, String type, Boolean isRead);

    /** 标记单条通知已读。 */
    NotificationReadData markRead(long notificationId);

    /** 标记当前用户全部未读通知为已读。 */
    NotificationReadAllData markAllRead();

    /** 当前用户未读通知数量。 */
    UnreadCountData unreadCount();
}
