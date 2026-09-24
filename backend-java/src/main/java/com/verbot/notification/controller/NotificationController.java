package com.verbot.notification.controller;

import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 通知模块接口（空骨架）。
 *
 * <p>用途：消息通知查询、已读标记、未读计数（写入侧由 Python 回调
 * POST /api/v1/callback/notifications 完成）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第十节（tag: notification）；职责见
 * {@code doc/架构决策记录.md} 五、Java 侧模块（责任：D）。</p>
 *
 * <p>契约端点清单：</p>
 * <ul>
 *   <li>GET /api/v1/notifications                  通知列表（分页，可按已读筛选）</li>
 *   <li>PUT /api/v1/notifications/{id}/read        标记单条已读</li>
 *   <li>PUT /api/v1/notifications/read-all         全部标记已读</li>
 *   <li>GET /api/v1/notifications/unread-count     未读数量</li>
 * </ul>
 *
 * <p>TODO(P1)：补全端点与 Service，数据源 {@code notifications} 表（is_read / read_at）。</p>
 */
@RestController
@RequestMapping("/api/v1/notifications")
public class NotificationController {
}