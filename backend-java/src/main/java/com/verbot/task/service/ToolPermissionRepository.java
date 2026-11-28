package com.verbot.task.service;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Repository;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Optional;

/**
 * {@code tool_permission_requests} 数据访问（V2-A1）。
 *
 * <p>只做 SQL 与行映射；归属校验/错误语义在 {@link ToolPermissionService}。
 * 所有「状态变更」都用条件 UPDATE（WHERE status=...），避免并发回执互相覆盖。</p>
 */
@Repository
public class ToolPermissionRepository {

    private static final RowMapper<ToolPermissionRecord> ROW_MAPPER = (rs, rowNum) -> mapRow(rs);

    private final JdbcTemplate jdbcTemplate;

    public ToolPermissionRepository(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /** 按幂等键查（不限状态）。 */
    public Optional<ToolPermissionRecord> find(long approvalTaskId, String requestId) {
        List<ToolPermissionRecord> rows = jdbcTemplate.query(
                "SELECT * FROM tool_permission_requests "
                        + "WHERE approval_task_id = ? AND request_id = ? LIMIT 1",
                ROW_MAPPER,
                approvalTaskId,
                requestId);
        return rows.stream().findFirst();
    }

    /**
     * 幂等插入：唯一键冲突返回 false（调用方回查首次结果）。
     *
     * <p>不使用「先查后写」：两个并发注册都可能查不到，唯一键是最终防线。</p>
     */
    public boolean insertIfAbsent(ToolPermissionRecord record) {
        try {
            jdbcTemplate.update(
                    "INSERT INTO tool_permission_requests ("
                            + "request_id, task_id, approval_task_id, user_id, agent_id, run_id, "
                            + "tool, risk, args_json, args_hash, policy_version, status, decision, "
                            + "reason, reason_code, last_error, workspace_path, step_order, tool_call_id, "
                            + "expires_at) "
                            + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL, ?, ?, ?, ?)",
                    record.requestId(),
                    record.taskId(),
                    record.approvalTaskId(),
                    record.userId(),
                    record.agentId(),
                    record.runId(),
                    record.tool(),
                    record.risk(),
                    record.argsJson(),
                    record.argsHash(),
                    record.policyVersion(),
                    record.status(),
                    record.reason(),
                    record.reasonCode(),
                    record.workspacePath(),
                    record.stepOrder(),
                    record.toolCallId(),
                    Timestamp.valueOf(record.expiresAt()));
            return true;
        } catch (DuplicateKeyException ex) {
            return false;
        }
    }

    /**
     * 认领一次回执：requested/failed → submitting。
     *
     * @return 1 = 本次成功认领；0 = 状态已变/已过期（调用方回查后按幂等/冲突/过期处理）
     */
    public int claim(long approvalTaskId, String requestId, String decision) {
        return jdbcTemplate.update(
                "UPDATE tool_permission_requests "
                        + "SET status = 'submitting', decision = ?, last_error = NULL, updated_at = NOW() "
                        + "WHERE approval_task_id = ? AND request_id = ? "
                        + "AND status IN ('requested', 'failed') AND expires_at > NOW()",
                decision,
                approvalTaskId,
                requestId);
    }

    /**
     * 转发 Python 成功：submitting → approved/denied（条件更新，防覆盖）。
     *
     * <p>R-03P：{@code reasonCode} 仅在列为 NULL 时写入（{@code COALESCE}），
     * 保留注册时由 Python 提供的更具体原因（如 no_approver/policy），不被 user 覆盖。</p>
     */
    public int markDecided(long approvalTaskId,
                           String requestId,
                           String decision,
                           String status,
                           long decidedBy,
                           String reasonCode) {
        return jdbcTemplate.update(
                "UPDATE tool_permission_requests "
                        + "SET status = ?, decision = ?, decided_by = ?, decided_at = NOW(), "
                        + "reason_code = COALESCE(reason_code, ?), "
                        + "last_error = NULL, updated_at = NOW() "
                        + "WHERE approval_task_id = ? AND request_id = ? "
                        + "AND status = 'submitting' AND decision = ?",
                status,
                decision,
                decidedBy,
                reasonCode,
                approvalTaskId,
                requestId,
                decision);
    }

    /** 转发失败：submitting → failed（保留原请求，允许同/异决定重试）。 */
    public int markFailed(long approvalTaskId, String requestId, String decision, String error) {
        return jdbcTemplate.update(
                "UPDATE tool_permission_requests "
                        + "SET status = 'failed', last_error = ?, updated_at = NOW() "
                        + "WHERE approval_task_id = ? AND request_id = ? "
                        + "AND status = 'submitting' AND decision = ?",
                truncate(error, 256),
                approvalTaskId,
                requestId,
                decision);
    }

    /** Python 侧已无挂起（404）或本地已过期：标记 expired（终态，不再重试）。 */
    public int markExpired(long approvalTaskId, String requestId, String reasonCode) {
        return jdbcTemplate.update(
                "UPDATE tool_permission_requests "
                        + "SET status = 'expired', reason_code = COALESCE(reason_code, ?), "
                        + "updated_at = NOW() "
                        + "WHERE approval_task_id = ? AND request_id = ? "
                        + "AND status IN ('requested', 'submitting', 'failed')",
                reasonCode,
                approvalTaskId,
                requestId);
    }

    /** best-effort：把该任务下已过期的 requested/failed 行标为 expired（超时原因）。 */
    public int expireOverdue(long approvalTaskId, String reasonCode) {
        return jdbcTemplate.update(
                "UPDATE tool_permission_requests "
                        + "SET status = 'expired', reason_code = COALESCE(reason_code, ?), "
                        + "updated_at = NOW() "
                        + "WHERE approval_task_id = ? AND status IN ('requested', 'failed') "
                        + "AND expires_at <= NOW()",
                reasonCode,
                approvalTaskId);
    }

    /** 该任务未过期的 pending（requested/submitting/failed），按过期时间升序。 */
    public List<ToolPermissionRecord> listPending(long approvalTaskId) {
        return jdbcTemplate.query(
                "SELECT * FROM tool_permission_requests "
                        + "WHERE approval_task_id = ? "
                        + "AND status IN ('requested', 'submitting', 'failed') "
                        + "AND expires_at > NOW() "
                        + "ORDER BY expires_at ASC, id ASC",
                ROW_MAPPER,
                approvalTaskId);
    }

    private static ToolPermissionRecord mapRow(ResultSet rs) throws SQLException {
        Timestamp expiresAt = rs.getTimestamp("expires_at");
        Timestamp decidedAt = rs.getTimestamp("decided_at");
        long decidedByValue = rs.getLong("decided_by");
        Long decidedBy = rs.wasNull() ? null : decidedByValue;
        int stepOrderValue = rs.getInt("step_order");
        Integer stepOrder = rs.wasNull() ? null : stepOrderValue;
        return new ToolPermissionRecord(
                rs.getLong("id"),
                rs.getString("request_id"),
                rs.getLong("task_id"),
                rs.getLong("approval_task_id"),
                rs.getLong("user_id"),
                rs.getLong("agent_id"),
                rs.getString("run_id"),
                rs.getString("tool"),
                rs.getString("risk"),
                rs.getString("args_json"),
                rs.getString("args_hash"),
                rs.getString("policy_version"),
                rs.getString("status"),
                rs.getString("decision"),
                rs.getString("reason"),
                rs.getString("reason_code"),
                rs.getString("last_error"),
                rs.getString("workspace_path"),
                stepOrder,
                rs.getString("tool_call_id"),
                expiresAt == null ? null : expiresAt.toLocalDateTime(),
                decidedBy,
                decidedAt == null ? null : decidedAt.toLocalDateTime());
    }

    private static String truncate(String value, int max) {
        if (value == null || value.length() <= max) {
            return value;
        }
        return value.substring(0, max);
    }
}