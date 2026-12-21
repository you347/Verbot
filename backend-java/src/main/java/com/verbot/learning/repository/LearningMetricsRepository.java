package com.verbot.learning.repository;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;

/**
 * 学习适应指标聚合只读查询（LA-2 / LA-10，GET /api/v1/learning/metrics）。
 *
 * <p>只读；全部按 user_id 隔离；SQL 参数化。统计口径见
 * docs/06-learning-adaptation-design.md §6.6。</p>
 */
@Repository
public class LearningMetricsRepository {

    private final JdbcTemplate jdbcTemplate;

    public LearningMetricsRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    public record TaskStats(long total, long completed, long reworked, long intervened, long fakeCompletion) {
    }

    public record FeedbackStats(long total, long useful, long contradiction) {
    }

    public record SkillDraftStats(long total, long approved) {
    }

    public record TokenStats(long totalTokens, long reflectionTokens) {
    }

    /** LA-15：按自然日聚合的任务量（全系统；自动降级连续 3 天 rework_rate 判定用）。 */
    public record DailyTaskStats(LocalDate day, long total, long reworked) {
    }

    /** LA-15：单用户按自然日任务指标（长期看板数据）。 */
    public record DailyUserTaskStats(LocalDate day, long total, long completed, long reworked,
                                     long intervened) {
    }

    /** LA-15：单用户按自然日反馈指标（长期看板数据）。 */
    public record DailyFeedbackStats(LocalDate day, long total, long useful, long contradiction) {
    }

    public TaskStats taskStats(long userId, LocalDateTime since) {
        String sql = "SELECT COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN t.status = 'done' THEN 1 ELSE 0 END), 0) AS completed, "
                + "COALESCE(SUM(CASE WHEN t.retry_count > 0 THEN 1 ELSE 0 END), 0) AS reworked, "
                + "COALESCE(SUM(CASE WHEN EXISTS (SELECT 1 FROM task_events e "
                + "WHERE e.task_id = t.id AND e.user_id = t.user_id "
                + "AND e.event_type IN ('clarify_requested','steer_applied','plan_confirmed') "
                + "AND e.created_at >= ?) THEN 1 ELSE 0 END), 0) AS intervened, "
                + "COALESCE(SUM(CASE WHEN t.status = 'done' AND EXISTS (SELECT 1 FROM task_events e "
                + "WHERE e.task_id = t.id AND e.user_id = t.user_id "
                + "AND e.event_type = 'completion_decided' "
                + "AND JSON_UNQUOTE(JSON_EXTRACT(e.payload, '$.completed')) = 'false') "
                + "THEN 1 ELSE 0 END), 0) AS fake_completion "
                + "FROM tasks t WHERE t.user_id = ? AND t.is_deleted = 0 AND t.created_at >= ?";
        return jdbcTemplate.query(sql, rs -> {
            if (!rs.next()) {
                return new TaskStats(0, 0, 0, 0, 0);
            }
            return new TaskStats(
                    rs.getLong("total"),
                    rs.getLong("completed"),
                    rs.getLong("reworked"),
                    rs.getLong("intervened"),
                    rs.getLong("fake_completion"));
        }, since, userId, since);
    }

    public FeedbackStats feedbackStats(long userId, LocalDateTime since) {
        String sql = "SELECT COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN `signal` IN ('task_reused_success','explicit_positive') "
                + "THEN 1 ELSE 0 END), 0) AS useful, "
                + "COALESCE(SUM(CASE WHEN `signal` IN "
                + "('explicit_negative','user_correction','memory_edited','memory_rejected') "
                + "THEN 1 ELSE 0 END), 0) AS contradiction "
                + "FROM memory_feedback WHERE user_id = ? AND created_at >= ?";
        return jdbcTemplate.query(sql, rs -> {
            if (!rs.next()) {
                return new FeedbackStats(0, 0, 0);
            }
            return new FeedbackStats(
                    rs.getLong("total"),
                    rs.getLong("useful"),
                    rs.getLong("contradiction"));
        }, userId, since);
    }

    /** LA-15：全系统反馈统计（自动降级 memory_contradiction_rate 判定用）。 */
    public FeedbackStats globalFeedbackStats(LocalDateTime since) {
        String sql = "SELECT COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN `signal` IN ('task_reused_success','explicit_positive') "
                + "THEN 1 ELSE 0 END), 0) AS useful, "
                + "COALESCE(SUM(CASE WHEN `signal` IN "
                + "('explicit_negative','user_correction','memory_edited','memory_rejected') "
                + "THEN 1 ELSE 0 END), 0) AS contradiction "
                + "FROM memory_feedback WHERE created_at >= ?";
        return jdbcTemplate.query(sql, rs -> {
            if (!rs.next()) {
                return new FeedbackStats(0, 0, 0);
            }
            return new FeedbackStats(
                    rs.getLong("total"),
                    rs.getLong("useful"),
                    rs.getLong("contradiction"));
        }, since);
    }

    /** LA-15：全系统按自然日任务量（仅未删除任务；created_at 归属日）。 */
    public List<DailyTaskStats> dailyTaskStats(LocalDateTime from, LocalDateTime to) {
        String sql = "SELECT DATE(created_at) AS day, COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN retry_count > 0 THEN 1 ELSE 0 END), 0) AS reworked "
                + "FROM tasks WHERE is_deleted = 0 AND created_at >= ? AND created_at < ? "
                + "GROUP BY DATE(created_at) ORDER BY day ASC";
        return jdbcTemplate.query(sql, (rs, rowNum) -> {
            java.sql.Date day = rs.getDate("day");
            return new DailyTaskStats(day == null ? null : day.toLocalDate(),
                    rs.getLong("total"), rs.getLong("reworked"));
        }, from, to);
    }

    /** LA-15：单用户按自然日任务量（长期指标看板；含完成/返工/人工介入）。 */
    public List<DailyUserTaskStats> dailyTaskStatsForUser(long userId, LocalDateTime from,
                                                          LocalDateTime to) {
        String sql = "SELECT DATE(t.created_at) AS day, COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN t.status = 'done' THEN 1 ELSE 0 END), 0) AS completed, "
                + "COALESCE(SUM(CASE WHEN t.retry_count > 0 THEN 1 ELSE 0 END), 0) AS reworked, "
                + "COALESCE(SUM(CASE WHEN EXISTS (SELECT 1 FROM task_events e "
                + "WHERE e.task_id = t.id AND e.user_id = t.user_id "
                + "AND e.event_type IN ('clarify_requested','steer_applied','plan_confirmed') "
                + "AND e.created_at >= ?) THEN 1 ELSE 0 END), 0) AS intervened "
                + "FROM tasks t WHERE t.user_id = ? AND t.is_deleted = 0 "
                + "AND t.created_at >= ? AND t.created_at < ? "
                + "GROUP BY DATE(t.created_at) ORDER BY day ASC";
        return jdbcTemplate.query(sql, (rs, rowNum) -> {
            java.sql.Date day = rs.getDate("day");
            return new DailyUserTaskStats(day == null ? null : day.toLocalDate(),
                    rs.getLong("total"), rs.getLong("completed"), rs.getLong("reworked"),
                    rs.getLong("intervened"));
        }, from, userId, from, to);
    }

    /** LA-15：单用户按自然日反馈量（长期指标看板；含有用/反证计数）。 */
    public List<DailyFeedbackStats> dailyFeedbackStatsForUser(long userId, LocalDateTime from,
                                                              LocalDateTime to) {
        String sql = "SELECT DATE(created_at) AS day, COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN `signal` IN ('task_reused_success','explicit_positive') "
                + "THEN 1 ELSE 0 END), 0) AS useful, "
                + "COALESCE(SUM(CASE WHEN `signal` IN "
                + "('explicit_negative','user_correction','memory_edited','memory_rejected') "
                + "THEN 1 ELSE 0 END), 0) AS contradiction "
                + "FROM memory_feedback WHERE user_id = ? AND created_at >= ? AND created_at < ? "
                + "GROUP BY DATE(created_at) ORDER BY day ASC";
        return jdbcTemplate.query(sql, (rs, rowNum) -> {
            java.sql.Date day = rs.getDate("day");
            return new DailyFeedbackStats(day == null ? null : day.toLocalDate(),
                    rs.getLong("total"), rs.getLong("useful"), rs.getLong("contradiction"));
        }, userId, from, to);
    }

    /** LA-15：活跃用户 ID 列表（站内通知接收人；fail-soft 由调用方 catch）。 */
    public List<Long> activeUserIds() {
        return jdbcTemplate.queryForList(
                "SELECT id FROM users WHERE is_deleted = 0 ORDER BY id ASC", Long.class);
    }

    /** LA-15：系统级审计日志（不含正文/密钥）。 */
    public void recordSystemLog(String module, String message) {
        jdbcTemplate.update(
                "INSERT INTO system_logs (user_id, level, module, message) VALUES (NULL, 'INFO', ?, ?)",
                module, message);
    }

    public SkillDraftStats skillDraftStats(long userId, LocalDateTime since) {
        String sql = "SELECT COUNT(*) AS total, "
                + "COALESCE(SUM(CASE WHEN status IN ('approved','superseded') "
                + "OR approved_skill_id IS NOT NULL THEN 1 ELSE 0 END), 0) AS approved "
                + "FROM skill_drafts WHERE user_id = ? AND created_at >= ?";
        return jdbcTemplate.query(sql, rs -> {
            if (!rs.next()) {
                return new SkillDraftStats(0, 0);
            }
            return new SkillDraftStats(rs.getLong("total"), rs.getLong("approved"));
        }, userId, since);
    }

    public TokenStats tokenStats(long userId, LocalDateTime since) {
        String sql = "SELECT "
                + "COALESCE(SUM(COALESCE(u.input_tokens, 0) + COALESCE(u.output_tokens, 0)), 0) AS total_tokens, "
                + "COALESCE(SUM(CASE WHEN EXISTS (SELECT 1 FROM task_events e "
                + "WHERE e.task_id = u.task_id AND e.event_type = 'reflection_completed' "
                + "AND JSON_UNQUOTE(JSON_EXTRACT(e.payload, '$.skipped_reason')) = 'none' "
                + "AND e.created_at >= ?) "
                + "THEN COALESCE(u.input_tokens, 0) + COALESCE(u.output_tokens, 0) ELSE 0 END), 0) AS reflection_tokens "
                + "FROM llm_usage u WHERE u.user_id = ? AND u.created_at >= ?";
        return jdbcTemplate.query(sql, rs -> {
            if (!rs.next()) {
                return new TokenStats(0, 0);
            }
            return new TokenStats(rs.getLong("total_tokens"), rs.getLong("reflection_tokens"));
        }, since, userId, since);
    }
}
