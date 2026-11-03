package com.verbot.memory.dto.response;

/**
 * 全局长期记忆索引重建结果，对应 {@code contracts/openapi/java-api.yaml#MemoryReindexData}。
 *
 * @param total 当前用户未删除的全局记忆总数
 * @param indexed 本次实际补建向量的条数
 * @param skipped 已有向量（或上游判定跳过）的条数
 */
public record MemoryReindexData(long total, long indexed, long skipped) {
}
