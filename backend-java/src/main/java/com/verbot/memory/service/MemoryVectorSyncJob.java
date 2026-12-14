package com.verbot.memory.service;

/**
 * 同步箱待处理行（只含坐标，不含正文）。
 *
 * @param id             同步箱行 ID
 * @param userId         用户 ID
 * @param memoryId       global_memories.id
 * @param action         upsert / delete
 * @param contentVersion 入箱时的版本快照
 * @param attempts       本次领取后的尝试次数（含本次）
 */
public record MemoryVectorSyncJob(
        long id,
        long userId,
        long memoryId,
        String action,
        int contentVersion,
        int attempts) {
}
