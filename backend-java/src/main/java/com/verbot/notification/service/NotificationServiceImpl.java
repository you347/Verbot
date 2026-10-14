package com.verbot.notification.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.notification.dto.response.NotificationItem;
import com.verbot.notification.dto.response.NotificationReadAllData;
import com.verbot.notification.dto.response.NotificationReadData;
import com.verbot.notification.dto.response.UnreadCountData;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 通知服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/更新强制带 {@code user_id}；越权访问一律 40401；</li>
 *   <li>列表默认按 {@code created_at} 倒序（最新在前），支持 {@code type / is_read} 过滤；</li>
 *   <li>已读标记幂等：已读的记录再次标记仍返回其既有 {@code read_at}；</li>
 *   <li>分页：手工 {@code LIMIT/OFFSET}（与 agent/task 模块一致）。</li>
 * </ul>
 */
@Service
public class NotificationServiceImpl implements NotificationService {

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    private final NotificationMapper notificationMapper;

    public NotificationServiceImpl(NotificationMapper notificationMapper) {
        this.notificationMapper = notificationMapper;
    }

    @Override
    public PageResult<NotificationItem> list(int page, int size, String type, Boolean isRead) {
        long userId = requireLoginUserId();
        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        LambdaQueryWrapper<Notification> wrapper = Wrappers.<Notification>lambdaQuery()
                .eq(Notification::getUserId, userId);
        if (StringUtils.hasText(type)) {
            wrapper.eq(Notification::getType, type);
        }
        if (isRead != null) {
            wrapper.eq(Notification::getIsRead, isRead);
        }
        long total = notificationMapper.selectCount(wrapper);
        wrapper.orderByDesc(Notification::getCreatedAt).orderByDesc(Notification::getId);
        List<NotificationItem> records = notificationMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toItem).toList();
        return PageResult.of(records, total, p, s);
    }

    @Override
    @Transactional
    public NotificationReadData markRead(long notificationId) {
        long userId = requireLoginUserId();
        Notification notification = notificationMapper.selectOne(Wrappers.<Notification>lambdaQuery()
                .eq(Notification::getId, notificationId)
                .eq(Notification::getUserId, userId)
                .last("LIMIT 1"));
        if (notification == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "通知不存在");
        }
        if (Boolean.TRUE.equals(notification.getIsRead())) {
            return new NotificationReadData(notification.getId(), Boolean.TRUE, notification.getReadAt());
        }
        LocalDateTime readAt = LocalDateTime.now();
        notificationMapper.update(null, Wrappers.<Notification>lambdaUpdate()
                .eq(Notification::getId, notificationId)
                .eq(Notification::getUserId, userId)
                .set(Notification::getIsRead, true)
                .set(Notification::getReadAt, readAt));
        return new NotificationReadData(notificationId, Boolean.TRUE, readAt);
    }

    @Override
    @Transactional
    public NotificationReadAllData markAllRead() {
        long userId = requireLoginUserId();
        long unread = notificationMapper.selectCount(Wrappers.<Notification>lambdaQuery()
                .eq(Notification::getUserId, userId)
                .eq(Notification::getIsRead, false));
        LocalDateTime readAt = LocalDateTime.now();
        if (unread > 0) {
            notificationMapper.update(null, Wrappers.<Notification>lambdaUpdate()
                    .eq(Notification::getUserId, userId)
                    .eq(Notification::getIsRead, false)
                    .set(Notification::getIsRead, true)
                    .set(Notification::getReadAt, readAt));
        }
        return new NotificationReadAllData((int) unread, readAt);
    }

    @Override
    public UnreadCountData unreadCount() {
        long userId = requireLoginUserId();
        long count = notificationMapper.selectCount(Wrappers.<Notification>lambdaQuery()
                .eq(Notification::getUserId, userId)
                .eq(Notification::getIsRead, false));
        return new UnreadCountData((int) count);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private NotificationItem toItem(Notification notification) {
        NotificationItem item = new NotificationItem();
        item.setId(notification.getId());
        item.setType(notification.getType());
        item.setTitle(notification.getTitle());
        item.setContent(notification.getContent());
        item.setAgentId(notification.getAgentId());
        item.setTaskId(notification.getTaskId());
        item.setIsRead(notification.getIsRead());
        item.setReadAt(notification.getReadAt());
        item.setCreatedAt(notification.getCreatedAt());
        return item;
    }
}
