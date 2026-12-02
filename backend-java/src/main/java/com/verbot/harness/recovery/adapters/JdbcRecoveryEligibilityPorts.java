package com.verbot.harness.recovery.adapters;

import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityService;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * 恢复资格判定只读端口的真实实现（H3-02）。
 *
 * <p><b>只读</b>：所有 SQL 都是 SELECT；不写 DB、不创建 run、不改任务状态。
 * 写权仍归 H3-01 {@code TaskRunRecoveryService} 与执行层。</p>
 *
 * <p><b>数据口径</b>：</p>
 * <ul>
 *   <li>tasks：status/user_id/agent_id/is_deleted/updated_at；软删任务返回
 *       {@code deleted=true}（由判定器拒绝）；</li>
 *   <li>task_runs：只取该 task 的 pending/running/ended，不多取其它任务；</li>
 *   <li>task_mandates：{@code active = revoked_at IS NULL}；未签发返回 {@code null}；</li>
 *   <li>task_run_recoveries：history 只统计 {@code policy=waiting_input_rehang} 的自动恢复；</li>
 *   <li>checkpoint：不直读 Python SQLite，经 {@link RecoveryPythonClient} 内部 HTTP 取短视图。</li>
 * </ul>
 *
 * <p><b>脱敏</b>：本类只投影短枚举/计数/run_id，不读取任务正文、工具参数或密钥；
 * 日志由客户端统一控制，不打印响应体。</p>
 */
@Component
public class JdbcRecoveryEligibilityPorts implements RecoveryEligibilityPorts {

    private static final String POLICY_WAITING_INPUT_REHANG =
            RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG;

    private final JdbcTemplate jdbcTemplate;

    private final RecoveryPythonClient pythonClient;

    public JdbcRecoveryEligibilityPorts(JdbcTemplate jdbcTemplate,
                                        RecoveryPythonClient pythonClient) {
        this.jdbcTemplate = jdbcTemplate;
        this.pythonClient = pythonClient;
    }

    @Override
    public TaskSnapshot loadTask(long taskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT id, status, user_id, agent_id, is_deleted, updated_at"
                        + " FROM tasks WHERE id = ?", taskId);
        if (rows.isEmpty()) {
            return null;
        }
        Map<String, Object> row = rows.get(0);
        return new TaskSnapshot(
                asLong(row, "id", taskId),
                asString(row, "status"),
                asLong(row, "user_id", null),
                asLong(row, "agent_id", null),
                asTruthy(row, "is_deleted"),
                asDateTime(row, "updated_at"));
    }

    @Override
    public List<RunSnapshot> listRuns(long taskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT run_id, state, ended_reason, ended_at FROM task_runs"
                        + " WHERE task_id = ? AND state IN ('pending','running','ended')"
                        + " ORDER BY id", taskId);
        List<RunSnapshot> runs = new ArrayList<>(rows.size());
        for (Map<String, Object> row : rows) {
            runs.add(new RunSnapshot(
                    asString(row, "run_id"),
                    asString(row, "state"),
                    asString(row, "ended_reason"),
                    asDateTime(row, "ended_at")));
        }
        return runs;
    }

    @Override
    public MandateSnapshot loadMandate(long taskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT revoked_at FROM task_mandates WHERE task_id = ? LIMIT 1", taskId);
        if (rows.isEmpty()) {
            return null;
        }
        LocalDateTime revokedAt = asDateTime(rows.get(0), "revoked_at");
        return new MandateSnapshot(revokedAt == null, revokedAt);
    }

    @Override
    public CheckpointSnapshot loadCheckpoint(String sourceRunId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT task_id FROM task_runs WHERE run_id = ? LIMIT 1", sourceRunId);
        if (rows.isEmpty()) {
            return null;
        }
        Long taskId = asLong(rows.get(0), "task_id", null);
        if (taskId == null || taskId <= 0) {
            return null;
        }
        RecoveryCheckpointView view = pythonClient.fetchCheckpoint(taskId, sourceRunId);
        if (view == null) {
            return null;
        }
        return new CheckpointSnapshot(
                view.state(),
                view.interrupts(),
                view.boundary(),
                view.unknownTool(),
                view.unfinishedNonIdempotentWrite());
    }

    @Override
    public SideEffectSnapshot loadSideEffects(long taskId) {
        // H3-04：按 task 维度统计（比 run 维度更保守）；查询失败由判定器 fail-closed。
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT"
                        + " (SELECT COUNT(*) FROM harness_jobs"
                        + "   WHERE task_id = ? AND state = 'unknown') AS unknown_jobs,"
                        + " (SELECT COUNT(*) FROM harness_jobs"
                        + "   WHERE task_id = ? AND state IN"
                        + "     ('queued','running','cancel_requested','cancel_failed'))"
                        + "   AS nonterminal_jobs,"
                        + " (SELECT COUNT(*) FROM tool_executions"
                        + "   WHERE task_id = ? AND state = 'unknown') AS unknown_tools,"
                        + " (SELECT COUNT(*) FROM tool_executions"
                        + "   WHERE task_id = ? AND state IN"
                        + "     ('pending','running','retry_wait')) AS nonterminal_tools,"
                        + " (SELECT COUNT(*) FROM tool_permission_requests"
                        + "   WHERE task_id = ? AND status IN ('requested','submitting')"
                        + "     AND expires_at > NOW()) AS pending_approvals",
                taskId, taskId, taskId, taskId, taskId);
        if (rows.isEmpty()) {
            return null;
        }
        Map<String, Object> row = rows.get(0);
        return new SideEffectSnapshot(
                intOf(row, "unknown_jobs"),
                intOf(row, "nonterminal_jobs"),
                intOf(row, "unknown_tools"),
                intOf(row, "nonterminal_tools"),
                intOf(row, "pending_approvals"));
    }

    @Override
    public RecoveryHistory loadHistory(long taskId, String sourceRunId, String reason) {
        // sameSource：该源 run 是否已自动恢复过（无论原因）；
        // sameReason：该任务在该原因下已自动恢复次数（每类失败上限 1 次）。
        // 只统计 H3-02 自动恢复策略（waiting_input_rehang），人工恢复不计入。
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(
                "SELECT"
                        + " (SELECT COUNT(*) FROM task_run_recoveries"
                        + "   WHERE source_run_id = ? AND policy = ?) AS same_source_cnt,"
                        + " (SELECT COUNT(*) FROM task_run_recoveries"
                        + "   WHERE task_id = ? AND reason = ? AND policy = ?) AS same_reason_cnt",
                sourceRunId, POLICY_WAITING_INPUT_REHANG,
                taskId, reason == null ? "" : reason, POLICY_WAITING_INPUT_REHANG);
        if (rows.isEmpty()) {
            return null;
        }
        Map<String, Object> row = rows.get(0);
        long sameSource = asLong(row, "same_source_cnt", 0L);
        long sameReason = asLong(row, "same_reason_cnt", 0L);
        return new RecoveryHistory(sameSource > 0, (int) Math.min(Integer.MAX_VALUE, sameReason));
    }

    // ------------------------------------------------------------------
    // 行映射（MySQL 驱动列标签大小写在不同配置下可能不同）
    // ------------------------------------------------------------------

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
        if (value == null) {
            return null;
        }
        String text = value.toString().trim();
        return text.isEmpty() ? null : text;
    }

    private static int intOf(Map<String, Object> row, String column) {
        Long value = asLong(row, column, 0L);
        return value == null ? 0 : (int) Math.min(Integer.MAX_VALUE, Math.max(0L, value));
    }

    private static Long asLong(Map<String, Object> row, String column, Long fallback) {
        Object value = first(row, column);
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value instanceof String text && !text.isBlank()) {
            try {
                return Long.parseLong(text.trim());
            } catch (NumberFormatException ignored) {
                return fallback;
            }
        }
        return fallback;
    }

    private static boolean asTruthy(Map<String, Object> row, String column) {
        Object value = first(row, column);
        if (value instanceof Boolean bool) {
            return bool;
        }
        if (value instanceof Number number) {
            return number.intValue() != 0;
        }
        if (value instanceof String text) {
            String trimmed = text.trim();
            return "1".equals(trimmed) || "true".equalsIgnoreCase(trimmed);
        }
        return false;
    }

    private static LocalDateTime asDateTime(Map<String, Object> row, String column) {
        Object value = first(row, column);
        if (value instanceof LocalDateTime dateTime) {
            return dateTime;
        }
        if (value instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        if (value instanceof java.util.Date date) {
            return new Timestamp(date.getTime()).toLocalDateTime();
        }
        return null;
    }
}