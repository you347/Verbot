package com.verbot.memory.repository;

import java.time.LocalDateTime;

/**
 * resolver 返回的最小可见记忆集合（不含 acl）。
 *
 * @param memoryId      global_memories.id
 * @param category      分类
 * @param content       MySQL 当前正文
 * @param version       版本号
 * @param validUntil    失效时间；null 表示长期有效
 * @param utilityScore  记忆效用分（LA-1 additive；旧数据 null 时按 0.500 处理）
 * @param confidence    可信度 low/medium/high（LA-1 additive）
 * @param verified      是否已验证（LA-1 additive）
 */
public record VisibleGlobalMemory(
        long memoryId,
        String category,
        String content,
        int version,
        LocalDateTime validUntil,
        Double utilityScore,
        String confidence,
        Boolean verified) {

    /** 旧五参构造（单测/旧调用方兼容）：效用字段为 null（由消费方按冷启动 0.5 处理）。 */
    public VisibleGlobalMemory(long memoryId, String category, String content,
                               int version, LocalDateTime validUntil) {
        this(memoryId, category, content, version, validUntil, null, null, null);
    }
}
