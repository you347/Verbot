package com.verbot.memory.repository;

import java.time.LocalDateTime;

/**
 * resolver 返回的最小可见记忆集合（不含 acl）。
 *
 * @param memoryId   global_memories.id
 * @param category   分类
 * @param content    MySQL 当前正文
 * @param version    版本号
 * @param validUntil 失效时间；null 表示长期有效
 */
public record VisibleGlobalMemory(
        long memoryId,
        String category,
        String content,
        int version,
        LocalDateTime validUntil) {
}
