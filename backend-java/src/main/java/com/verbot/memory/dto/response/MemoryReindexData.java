package com.verbot.memory.dto.response;

/**
 * 全局长期记忆全量对账结果，对应 {@code contracts/openapi/java-api.yaml#MemoryReindexData}。
 *
 * <p>CLC-R1 / R1-A：该端点只把当前用户全部 `global_memories` 分批写入同步箱，
 * 实际向量写入/删除由 Java 同步 worker 异步完成。</p>
 *
 * <ul>
 *   <li>{@code enqueued}：入箱总条数 = {@code upsert + delete}；</li>
 *   <li>{@code upsert}：approved、未删除、未过期的入箱条数；</li>
 *   <li>{@code delete}：pending/rejected/已删除/过期的入箱条数；</li>
 *   <li>{@code total}：扫描总数（deprecated，仅兼容旧客户端）；</li>
 *   <li>{@code indexed}：兼容别名，等于 {@code upsert}（deprecated）；</li>
 *   <li>{@code skipped}：兼容别名，等于 {@code delete}（deprecated）。</li>
 * </ul>
 *
 * @param total 扫描总数（deprecated，兼容字段）
 * @param indexed 兼容别名，等于 upsert（deprecated）
 * @param skipped 兼容别名，等于 delete（deprecated）
 * @param enqueued 入箱总条数（upsert + delete）
 * @param upsert 入箱 upsert 条数
 * @param delete 入箱 delete 条数
 */
public record MemoryReindexData(
        long total,
        long indexed,
        long skipped,
        long enqueued,
        long upsert,
        long delete) {
}
