package com.verbot.memory.repository;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Repository;

import java.time.LocalDateTime;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import java.util.stream.Collectors;

/**
 * {@code global_memories} 权威状态只读访问（CLC-R1 / R1-A）。
 *
 * <p>为什么用显式 SQL 而不是回调包实体：{@code com.verbot.callback.entity.GlobalMemory}
 * 不映射 {@code version} / {@code valid_until}，而 resolver、同步 worker 与全量对账
 * 必须以这两列为准。本类<b>只读</b>，不写任何表。</p>
 *
 * <p>SQL 全部参数化；{@code IN (?)} 占位符由已校验的正整数 ID 生成，不接受调用方拼接。</p>
 */
@Repository
public class GlobalMemoryAuthorityRepository {

    /** 可见性口径（与 resolver 契约一致）：approved、未删除、未过期。 */
    static final String VISIBLE_CONDITION =
            "review_status = 'approved' AND is_deleted = 0 "
                    + "AND (valid_until IS NULL OR valid_until > NOW())";

    private static final RowMapper<VisibleGlobalMemory> VISIBLE_MAPPER = (rs, rowNum) ->
            new VisibleGlobalMemory(
                    rs.getLong("id"),
                    rs.getString("category"),
                    rs.getString("content"),
                    rs.getInt("version"),
                    rs.getTimestamp("valid_until") == null
                            ? null
                            : rs.getTimestamp("valid_until").toLocalDateTime(),
                    rs.getBigDecimal("utility_score") == null
                            ? null
                            : rs.getBigDecimal("utility_score").doubleValue(),
                    rs.getString("confidence"),
                    rs.getBoolean("verified"));

    private static final RowMapper<GlobalMemoryState> STATE_MAPPER = (rs, rowNum) ->
            new GlobalMemoryState(
                    rs.getLong("id"),
                    rs.getString("category"),
                    rs.getString("content"),
                    rs.getString("review_status"),
                    rs.getBoolean("is_deleted"),
                    rs.getInt("version"),
                    rs.getTimestamp("valid_until") == null
                            ? null
                            : rs.getTimestamp("valid_until").toLocalDateTime());

    private final JdbcTemplate jdbcTemplate;

    public GlobalMemoryAuthorityRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 用户是否存在（不泄露记忆存在性）。 */
    public boolean userExists(long userId) {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM users WHERE id = ?", Integer.class, userId);
        return count != null && count > 0;
    }

    /**
     * 按用户 + ID 集合回读**当前仍可见**的记忆（正文来自 MySQL）。
     *
     * @param userId 用户 ID
     * @param ids    已去重、升序的正整数 ID
     */
    public List<VisibleGlobalMemory> findVisible(long userId, Collection<Long> ids) {
        if (ids == null || ids.isEmpty()) {
            return List.of();
        }
        String placeholders = ids.stream().map(id -> "?").collect(Collectors.joining(","));
        String sql = "SELECT id, category, content, version, valid_until, "
                + "utility_score, confidence, verified FROM global_memories "
                + "WHERE user_id = ? AND " + VISIBLE_CONDITION
                + " AND id IN (" + placeholders + ") ORDER BY id ASC";
        Object[] args = new Object[ids.size() + 1];
        args[0] = userId;
        int index = 1;
        for (Long id : ids) {
            args[index++] = id;
        }
        return jdbcTemplate.query(sql, VISIBLE_MAPPER, args);
    }

    /**
     * MySQL FULLTEXT ngram 词面检索（LA-2 / LA-07）。
     *
     * <p>仅返回可见记忆（approved / 未删除 / 未过期），按相关度降序、id 升序；
     * {@code q}、{@code user_id}、{@code limit} 全部参数化。</p>
     */
    public List<com.verbot.memory.dto.response.CallbackGlobalMemorySearchItem> searchVisibleFulltext(
            long userId, String query, int limit) {
        if (query == null || query.isBlank()) {
            return List.of();
        }
        String sql = "SELECT id, category, content, version, valid_until, utility_score, confidence, verified, "
                + "MATCH(content) AGAINST (? IN NATURAL LANGUAGE MODE) AS score "
                + "FROM global_memories WHERE user_id = ? AND " + VISIBLE_CONDITION
                + " AND MATCH(content) AGAINST (? IN NATURAL LANGUAGE MODE) "
                + "ORDER BY score DESC, id ASC LIMIT ?";
        return jdbcTemplate.query(sql,
                (rs, rowNum) -> new com.verbot.memory.dto.response.CallbackGlobalMemorySearchItem(
                        rs.getLong("id"),
                        rs.getString("category"),
                        rs.getString("content"),
                        rs.getInt("version"),
                        rs.getTimestamp("valid_until") == null
                                ? null
                                : rs.getTimestamp("valid_until").toLocalDateTime(),
                        rowNum + 1,
                        rs.getDouble("score"),
                        rs.getBigDecimal("utility_score") == null
                                ? null
                                : rs.getBigDecimal("utility_score").doubleValue(),
                        rs.getString("confidence"),
                        rs.getBoolean("verified")),
                query, userId, query, limit);
    }

    /** 读取一条记忆的权威状态（含已删除，供同步 worker 重新判定）。 */
    public Optional<GlobalMemoryState> findState(long userId, long memoryId) {
        List<GlobalMemoryState> rows = jdbcTemplate.query(
                "SELECT id, category, content, review_status, is_deleted, version, valid_until "
                        + "FROM global_memories WHERE user_id = ? AND id = ? LIMIT 1",
                STATE_MAPPER, userId, memoryId);
        return rows.stream().findFirst();
    }

    /** 当前用户记忆总数（含 pending/rejected/deleted，供全量对账分页）。 */
    public long countAll(long userId) {
        Long count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM global_memories WHERE user_id = ?", Long.class, userId);
        return count == null ? 0L : count;
    }

    /**
     * 全量对账分页扫描（含 pending/rejected/deleted）。
     *
     * <p>只取对账需要的列，不把正文带进分页循环。</p>
     */
    public List<GlobalMemoryState> scanForReconcile(long userId, int limit, long offset) {
        return jdbcTemplate.query(
                "SELECT id, review_status, is_deleted, version, valid_until "
                        + "FROM global_memories WHERE user_id = ? ORDER BY id ASC LIMIT ? OFFSET ?",
                (rs, rowNum) -> new GlobalMemoryState(
                        rs.getLong("id"),
                        null,
                        null,
                        rs.getString("review_status"),
                        rs.getBoolean("is_deleted"),
                        rs.getInt("version"),
                        rs.getTimestamp("valid_until") == null
                                ? null
                                : rs.getTimestamp("valid_until").toLocalDateTime()),
                userId, limit, offset);
    }

    /** 当前时间的统一口径（测试可覆盖）。 */
    public LocalDateTime now() {
        return LocalDateTime.now();
    }
}
