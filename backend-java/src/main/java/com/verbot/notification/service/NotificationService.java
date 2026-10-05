package com.verbot.notification.service;

import org.springframework.stereotype.Service;

/**
 * 通知模块服务（空骨架）。
 *
 * <p>用途：承载通知查询与已读标记，对应表 {@code notifications}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十节（tag: notification）；
 * {@code database/schema.sql} notifications 表（type: agent_error/task_done/system_update/
 * waiting_input；is_read / read_at）。</p>
 *
 * <p>TODO(P1)：实现 list / markRead / markAllRead / unreadCount；
 * 查询与更新必须带 user_id 隔离。本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class NotificationService {
}