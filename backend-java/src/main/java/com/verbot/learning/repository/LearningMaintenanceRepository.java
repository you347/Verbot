package com.verbot.learning.repository;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

/**
 * LA-15 效用衰减作业数据访问（shared global_memories 仅 Java 写）。
 */
@Repository
public class LearningMaintenanceRepository {

    private final JdbcTemplate jdbcTemplate;

    public LearningMaintenanceRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public record GlobalMemoryUtilityRow(long id, long userId, int version,
                                         BigDecimal utilityScore, LocalDateTime updatedAt) {
    }

    public List<GlobalMemoryUtilityRow> listGlobalDecayCandidates(int limit) {
        String sql = "SELECT id, user_id, version, utility_score, updated_at FROM global_memories "
                + "WHERE is_deleted = 0 AND utility_score IS NOT NULL "
                + "AND ABS(utility_score - 0.5) > 0.0005 ORDER BY id ASC LIMIT ?";
        return jdbcTemplate.query(sql, (rs, rowNum) -> new GlobalMemoryUtilityRow(
                rs.getLong("id"),
                rs.getLong("user_id"),
                rs.getInt("version"),
                rs.getBigDecimal("utility_score"),
                rs.getObject("updated_at", LocalDateTime.class)), Math.max(1, limit));
    }

    /** 乐观锁更新效用并刷新 updated_at（作为下次衰减/反馈的时间基线）；返回受影响行数。 */
    public int updateGlobalUtility(long id, long userId, int expectedVersion,
                                   BigDecimal utility, LocalDateTime now) {
        String sql = "UPDATE global_memories SET utility_score = ?, version = version + 1, "
                + "updated_at = ? WHERE id = ? AND user_id = ? AND version = ? AND is_deleted = 0";
        return jdbcTemplate.update(sql, utility, now, id, userId, expectedVersion);
    }
}
