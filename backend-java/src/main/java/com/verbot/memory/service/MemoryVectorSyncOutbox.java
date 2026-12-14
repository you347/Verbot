package com.verbot.memory.service;

import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;
import com.verbot.memory.repository.GlobalMemoryState;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 共享记忆向量同步箱（CLC-R1 / R1-A，01 §4.1/§4.4）。
 *
 * <p>只保存坐标（user_id / memory_id / action / content_version / 调度状态），
 * <b>不保存正文</b>。入箱与业务变更在同一个 MySQL 事务内完成：入箱失败会抛异常，
 * 由 {@code MemoryServiceImpl} 的事务回滚业务写入。</p>
 */
@Service
public class MemoryVectorSyncOutbox {

    /** 同步箱领取后超过该时间仍未完成，视为 worker 崩溃并重新入队。 */
    private static final int INFLIGHT_STALE_MINUTES = 10;

    static final String ENQUEUE_SQL =
            "INSERT INTO memory_vector_sync "
                    + "(user_id, memory_id, action, content_version, status, attempts, "
                    + "next_attempt_at, created_at, updated_at) "
                    + "VALUES (?, ?, ?, ?, 'pending', 0, NOW(), NOW(), NOW()) "
                    + "ON DUPLICATE KEY UPDATE id = id";

    static final String CLAIM_SQL =
            "SELECT id, user_id, memory_id, action, content_version, attempts "
                    + "FROM memory_vector_sync "
                    + "WHERE status = 'pending' AND next_attempt_at <= NOW() "
                    + "ORDER BY id ASC LIMIT ? FOR UPDATE SKIP LOCKED";

    private final JdbcTemplate jdbcTemplate;

    private final GlobalMemoryAuthorityRepository authorityRepository;

    public MemoryVectorSyncOutbox(JdbcTemplate jdbcTemplate,
                                  GlobalMemoryAuthorityRepository authorityRepository) {
        this.jdbcTemplate = jdbcTemplate;
        this.authorityRepository = authorityRepository;
    }

    /**
     * 按记忆当前权威状态入箱（生命周期动作统一入口）。
     *
     * <p>approved 且未删且未过期 → {@code upsert}；其余（pending/rejected/deleted/过期）
     * → {@code delete}。版本取 MySQL 当前 {@code version}。</p>
     */
    public void enqueueCurrentState(long userId, long memoryId) {
        GlobalMemoryState state = authorityRepository.findState(userId, memoryId)
                .orElse(null);
        if (state == null) {
            enqueue(userId, memoryId, "delete", 1);
            return;
        }
        boolean visible = state.isVisible(authorityRepository.now());
        enqueue(userId, memoryId, visible ? "upsert" : "delete", state.version());
    }

    /** 幂等入箱：同一 (user_id, memory_id, action, content_version) 只保留一行。 */
    public void enqueue(long userId, long memoryId, String action, int contentVersion) {
        jdbcTemplate.update(ENQUEUE_SQL, userId, memoryId, action, contentVersion);
    }

    /**
     * 领取到期行并置为 {@code inflight}（同一事务内 {@code FOR UPDATE SKIP LOCKED}）。
     *
     * @return 本次领取的行（{@code attempts} 已加 1）
     */
    @Transactional
    public List<MemoryVectorSyncJob> claimDue(int limit) {
        jdbcTemplate.update(
                "UPDATE memory_vector_sync SET status = 'pending', next_attempt_at = NOW() "
                        + "WHERE status = 'inflight' AND updated_at < DATE_SUB(NOW(), INTERVAL "
                        + INFLIGHT_STALE_MINUTES + " MINUTE)");
        List<MemoryVectorSyncJob> jobs = jdbcTemplate.query(CLAIM_SQL, (rs, rowNum) ->
                new MemoryVectorSyncJob(
                        rs.getLong("id"),
                        rs.getLong("user_id"),
                        rs.getLong("memory_id"),
                        rs.getString("action"),
                        rs.getInt("content_version"),
                        rs.getInt("attempts") + 1),
                limit);
        for (MemoryVectorSyncJob job : jobs) {
            jdbcTemplate.update(
                    "UPDATE memory_vector_sync SET status = 'inflight', attempts = attempts + 1 "
                            + "WHERE id = ? AND status = 'pending'",
                    job.id());
        }
        return jobs;
    }

    /** 同步目标已达成（含 stale：更高版本已在 Python 生效）。 */
    public void markDone(long id) {
        jdbcTemplate.update(
                "UPDATE memory_vector_sync SET status = 'done', last_error_code = NULL WHERE id = ?",
                id);
    }

    /** 可重试失败：按退避时间重新排队。 */
    public void scheduleRetry(long id, LocalDateTime nextAttemptAt, String errorCode) {
        jdbcTemplate.update(
                "UPDATE memory_vector_sync SET status = 'pending', next_attempt_at = ?, "
                        + "last_error_code = ? WHERE id = ?",
                nextAttemptAt, errorCode, id);
    }

    /** 超过最大尝试次数：置 {@code dead}（只影响索引可用性，不影响读时安全）。 */
    public void markDead(long id, String errorCode) {
        jdbcTemplate.update(
                "UPDATE memory_vector_sync SET status = 'dead', last_error_code = ? WHERE id = ?",
                errorCode, id);
    }
}
