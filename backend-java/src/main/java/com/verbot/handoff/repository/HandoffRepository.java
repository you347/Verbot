package com.verbot.handoff.repository;

import java.time.LocalDateTime;

/**
 * 交接契约数据访问抽象（CLC-R1 / H1）。
 *
 * <p>放在 handoff 包内，避免改动既有 {@code com.verbot.task} / {@code callback} 包；
 * 生产实现使用 {@code JdbcTemplate}。只提供 INSERT / SELECT，没有 UPDATE / DELETE，
 * 从接口层保证 {@code task_handoffs} 只追加。</p>
 */
public interface HandoffRepository {

    /** 任务归属快照；{@code null} 表示任务不存在。 */
    record TaskOwnership(long userId, boolean deleted) {
    }

    /** {@code task_handoffs} 一行。 */
    record HandoffRow(
            Long id,
            long taskId,
            long userId,
            String runId,
            String sessionId,
            int contractVersion,
            String handoffHash,
            String payloadJson,
            LocalDateTime createdAt) {
    }

    /** 读取任务归属；不存在返回 {@code null}。 */
    TaskOwnership findTaskOwnership(long taskId);

    /** 按唯一键 {@code (task_id, run_id, handoff_hash)} 读取已有行。 */
    HandoffRow findByUniqueKey(long taskId, String runId, String handoffHash);

    /** 按 id 读取（INSERT 后取回 created_at）。 */
    HandoffRow findById(long id);

    /** 按任务（可限定 run）取 {@code id DESC LIMIT 1}；不存在返回 {@code null}。 */
    HandoffRow findLatest(long taskId, long userId, String runIdOrNull);

    /** 只 INSERT，返回自增 id。 */
    long insert(HandoffRow row);
}
