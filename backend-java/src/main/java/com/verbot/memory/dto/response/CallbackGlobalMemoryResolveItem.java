package com.verbot.memory.dto.response;

import java.time.LocalDateTime;

/**
 * 单条可见共享记忆（最小集合，不含 acl 等内部字段）。
 *
 * @param memoryId   global_memories.id
 * @param category   记忆分类
 * @param content    MySQL 当前正文（不信任调用方传入值）
 * @param version    global_memories.version
 * @param validUntil 有效期截止时间；null 表示长期有效
 */
public record CallbackGlobalMemoryResolveItem(
        long memoryId,
        String category,
        String content,
        int version,
        LocalDateTime validUntil) {
}
