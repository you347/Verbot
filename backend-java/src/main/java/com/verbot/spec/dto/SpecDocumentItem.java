package com.verbot.spec.dto;

import java.time.LocalDateTime;

/**
 * 规格文档列表项 / 详情。
 *
 * <p>只回原始三段正文与时间戳，不在后端拼「已更新 x 分钟前」这类文案 —— 文案属于展示层。</p>
 */
public record SpecDocumentItem(
        Long id,
        String title,
        String requirement,
        String design,
        String tasks,
        LocalDateTime createdAt,
        LocalDateTime updatedAt) {
}
