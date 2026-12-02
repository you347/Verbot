package com.verbot.harness.recovery.service;

import com.verbot.harness.recovery.controller.RecoveryStatusData;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * 恢复状态只读查询（H3-04 边界补口；不写库）。
 *
 * <p>关联 {@code tasks.status} 与 target {@code task_runs.state}，供 Python 启动 drain
 * 在重放 resume Effect 前复核 Java 是否已经补偿。查询失败显式抛出，由调用方 fail-closed。</p>
 */
@Service
public class RecoveryStatusService {

    private static final String SQL =
            "SELECT r.recovery_id, r.status, r.task_id, r.source_run_id, r.target_run_id,"
                    + " t.status AS task_status, tr.state AS target_run_state"
                    + " FROM task_run_recoveries r"
                    + " LEFT JOIN tasks t ON t.id = r.task_id"
                    + " LEFT JOIN task_runs tr ON tr.run_id = r.target_run_id"
                    + " WHERE r.recovery_id = ?";

    private final JdbcTemplate jdbcTemplate;

    public RecoveryStatusService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 按 recovery_id 查询；不存在返回 empty。 */
    public Optional<RecoveryStatusData> find(String recoveryId) {
        if (recoveryId == null || recoveryId.isBlank()) {
            return Optional.empty();
        }
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(SQL, recoveryId.trim());
        if (rows.isEmpty()) {
            return Optional.empty();
        }
        Map<String, Object> row = rows.get(0);
        return Optional.of(new RecoveryStatusData(
                asString(row, "recovery_id"),
                asString(row, "status"),
                asLong(row, "task_id"),
                asString(row, "task_status"),
                asString(row, "source_run_id"),
                asString(row, "target_run_id"),
                asString(row, "target_run_state")));
    }

    private static Object first(Map<String, Object> row, String column) {
        if (row.containsKey(column)) {
            return row.get(column);
        }
        for (Map.Entry<String, Object> entry : row.entrySet()) {
            if (entry.getKey() != null && entry.getKey().equalsIgnoreCase(column)) {
                return entry.getValue();
            }
        }
        return null;
    }

    private static String asString(Map<String, Object> row, String column) {
        Object value = first(row, column);
        return value == null ? null : value.toString();
    }

    private static Long asLong(Map<String, Object> row, String column) {
        Object value = first(row, column);
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value instanceof String text && !text.isBlank()) {
            try {
                return Long.parseLong(text.trim());
            } catch (NumberFormatException ignored) {
                return null;
            }
        }
        return null;
    }
}