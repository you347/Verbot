package com.verbot.integration.dto;

import java.time.LocalDateTime;

/**
 * 派发记录（列表/创建响应）。
 *
 * @param id          记录 ID
 * @param taskId      来源任务 ID
 * @param target      kwey / daymind
 * @param title       标题
 * @param status      created / pending / completed / failed
 * @param externalRef 外部引用（Kwey 笔记路径 / DayMind 任务 ID 列表）
 * @param detail      可读详情
 * @param createdAt   创建时间
 * @param updatedAt   更新时间
 */
public record DispatchItem(
        Long id,
        Long taskId,
        String target,
        String title,
        String status,
        String externalRef,
        String detail,
        LocalDateTime createdAt,
        LocalDateTime updatedAt) {
}
