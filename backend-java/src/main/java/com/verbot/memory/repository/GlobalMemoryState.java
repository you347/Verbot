package com.verbot.memory.repository;

import java.time.LocalDateTime;

/**
 * {@code global_memories} 权威状态行（只含同步/对账需要的列，不含 acl）。
 *
 * <p>本记录与 {@code GlobalMemory} 实体分开：回调包实体不映射 {@code version} /
 * {@code valid_until}，而同步箱与 resolver 必须以这两列为准。</p>
 *
 * @param id           记忆 ID
 * @param category     分类
 * @param content      正文（仅在 upsert 时使用，不得写日志/同步箱）
 * @param reviewStatus 审核状态
 * @param deleted      是否软删除
 * @param version      版本号
 * @param validUntil   失效时间；null 表示长期有效
 */
public record GlobalMemoryState(
        long id,
        String category,
        String content,
        String reviewStatus,
        boolean deleted,
        int version,
        LocalDateTime validUntil) {

    /** 是否当前可见：approved、未删除、未过期（与 resolver SQL 同口径）。 */
    public boolean isVisible(LocalDateTime now) {
        return "approved".equals(reviewStatus)
                && !deleted
                && (validUntil == null || validUntil.isAfter(now));
    }
}
