package com.verbot.handoff.repository;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.jdbc.support.KeyHolder;
import org.springframework.stereotype.Repository;

import java.sql.PreparedStatement;
import java.time.LocalDateTime;
import java.util.List;

/**
 * {@link HandoffRepository} 的 MySQL 实现（CLC-R1 / H1）。
 *
 * <p>SQL 全部参数化；只有 SELECT 与 INSERT，没有 UPDATE/DELETE，
 * 满足 {@code task_handoffs} 只追加的契约要求。</p>
 */
@Repository
public class JdbcHandoffRepository implements HandoffRepository {

    private static final String INSERT_SQL = "INSERT INTO task_handoffs"
            + " (task_id, run_id, session_id, user_id, contract_version, handoff_hash, payload_json)"
            + " VALUES (?, ?, ?, ?, ?, ?, ?)";

    private static final String SELECT_COLUMNS = "SELECT id, task_id, user_id, run_id, session_id,"
            + " contract_version, handoff_hash, payload_json, created_at FROM task_handoffs";

    private static final RowMapper<HandoffRow> ROW_MAPPER = (resultSet, rowNum) ->
            new HandoffRow(
                    resultSet.getLong("id"),
                    resultSet.getLong("task_id"),
                    resultSet.getLong("user_id"),
                    resultSet.getString("run_id"),
                    resultSet.getString("session_id"),
                    resultSet.getInt("contract_version"),
                    resultSet.getString("handoff_hash"),
                    resultSet.getString("payload_json"),
                    toLocalDateTime(resultSet.getTimestamp("created_at")));

    private final JdbcTemplate jdbcTemplate;

    public JdbcHandoffRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public TaskOwnership findTaskOwnership(long taskId) {
        List<TaskOwnership> rows = jdbcTemplate.query(
                "SELECT user_id, is_deleted FROM tasks WHERE id = ?",
                (resultSet, rowNum) -> new TaskOwnership(
                        resultSet.getLong("user_id"),
                        tinyInt(resultSet.getObject("is_deleted"))),
                taskId);
        return rows.isEmpty() ? null : rows.get(0);
    }

    @Override
    public HandoffRow findByUniqueKey(long taskId, String runId, String handoffHash) {
        List<HandoffRow> rows = jdbcTemplate.query(
                SELECT_COLUMNS + " WHERE task_id = ? AND run_id = ? AND handoff_hash = ?",
                ROW_MAPPER, taskId, runId, handoffHash);
        return rows.isEmpty() ? null : rows.get(0);
    }

    @Override
    public HandoffRow findById(long id) {
        List<HandoffRow> rows = jdbcTemplate.query(
                SELECT_COLUMNS + " WHERE id = ?", ROW_MAPPER, id);
        return rows.isEmpty() ? null : rows.get(0);
    }

    @Override
    public HandoffRow findLatest(long taskId, long userId, String runIdOrNull) {
        if (runIdOrNull == null) {
            List<HandoffRow> rows = jdbcTemplate.query(
                    SELECT_COLUMNS + " WHERE task_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1",
                    ROW_MAPPER, taskId, userId);
            return rows.isEmpty() ? null : rows.get(0);
        }
        List<HandoffRow> rows = jdbcTemplate.query(
                SELECT_COLUMNS + " WHERE task_id = ? AND user_id = ? AND run_id = ?"
                        + " ORDER BY id DESC LIMIT 1",
                ROW_MAPPER, taskId, userId, runIdOrNull);
        return rows.isEmpty() ? null : rows.get(0);
    }

    @Override
    public long insert(HandoffRow row) {
        KeyHolder keyHolder = new GeneratedKeyHolder();
        jdbcTemplate.update(connection -> {
            PreparedStatement statement = connection.prepareStatement(INSERT_SQL, new String[]{"id"});
            statement.setLong(1, row.taskId());
            statement.setString(2, row.runId());
            statement.setString(3, row.sessionId());
            statement.setLong(4, row.userId());
            statement.setInt(5, row.contractVersion());
            statement.setString(6, row.handoffHash());
            statement.setString(7, row.payloadJson());
            return statement;
        }, keyHolder);
        Number key = keyHolder.getKey();
        if (key == null) {
            throw new IllegalStateException("task_handoffs 插入未返回自增 id");
        }
        return key.longValue();
    }

    private static LocalDateTime toLocalDateTime(java.sql.Timestamp timestamp) {
        return timestamp == null ? null : timestamp.toLocalDateTime();
    }

    /**
     * 读 {@code TINYINT(1)}：Connector/J 默认 {@code tinyInt1isBit=true}，
     * 可能返回 {@link Boolean} 而非 {@link Number}。
     */
    private static boolean tinyInt(Object value) {
        if (value instanceof Boolean flag) {
            return flag;
        }
        return value instanceof Number number && number.intValue() != 0;
    }
}
