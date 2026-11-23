package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunListData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * AgentRun 只读投影查询（WB-7 · D1/D5 已签口径；WB-9 追加单 run 详情）。
 *
 * <p><b>派生而非落库</b>：{@code agent_run_id = task_runs.run_id}；父子归属由
 * {@code tasks.parent_task_id} + 父任务 {@code tasks.agent_id} 读侧 join 得到；
 * 不建表、不加列、不改写事件 payload、不新增 WS。</p>
 *
 * <p><b>查询口径</b>：返回该任务自身 run + 直接子任务（{@code parent_task_id = task_id}）
 * runs；只含有 {@code run_id} 的行（{@code JOIN task_runs} + {@code run_id IS NOT NULL}），
 * legacy 无 run 的任务不伪造占位。排序：自身在前 → 子任务 {@code task_id} 升序 →
 * 同任务 {@code attempt_no, id} 升序（稳定，可重复对拍）。</p>
 *
 * <p><b>单 run 详情（WB-9）</b>：{@link #getAgentRun(String)} 以 {@code run_id} 反查
 * {@code task_runs → tasks}，返回同形状的 {@link AgentRunItem}；run_id 非 UUID 格式
 * 40001，不存在/越权/软删统一 40401。只读。</p>
 *
 * <p><b>归属</b>：tasks.user_id = 当前登录用户且未软删；不存在/越权/软删统一
 * 40401（不枚举）。只读：不写回业务表。</p>
 *
 * <p><b>敏感字段</b>：agent_configs 只取 {@code name}；绝不返回 system_prompt/api_key。</p>
 */
@Service
public class AgentRunQueryService {

    /** 归属校验：与 WB-3c 事件读端一致（user_id + is_deleted，缺省按未删除）。 */
    private static final String SELECT_OWNED_TASK =
            "SELECT user_id, is_deleted FROM tasks WHERE id = ?";

    /**
     * 自身 + 直接子任务的 run 投影。
     *
     * <p>LEFT JOIN 父任务只为派生 {@code parent_agent_id}（顶层任务自然为 null）；
     * LEFT JOIN agent_configs 只取名称（Agent 被删除/缺失时名称为 null，不伪造）。
     * {@code ORDER BY CASE} 使自身行固定在前，其后子任务按 task_id 升序。
     * 查询仍以 {@code user_id} 兜底过滤（子任务行同样必须属于当前用户，防数据异常越权）。</p>
     */
    private static final String SELECT_RUNS =
            "SELECT t.id AS task_id, t.parent_task_id, p.agent_id AS parent_agent_id,"
                    + " t.agent_id, a.name AS agent_name, t.status, t.workspace_path,"
                    + " t.result_summary AS summary, r.run_id, r.state AS run_state,"
                    + " r.attempt_no, r.started_at, r.ended_at, r.ended_reason"
                    + " FROM tasks t"
                    + " JOIN task_runs r ON r.task_id = t.id"
                    + " LEFT JOIN tasks p ON p.id = t.parent_task_id"
                    + " LEFT JOIN agent_configs a ON a.id = t.agent_id"
                    + " WHERE (t.id = ? OR t.parent_task_id = ?)"
                    + " AND t.user_id = ? AND t.is_deleted = 0 AND r.run_id IS NOT NULL"
                    + " ORDER BY CASE WHEN t.id = ? THEN 0 ELSE 1 END,"
                    + " t.id ASC, r.attempt_no ASC, r.id ASC";

    /**
     * 单 run 详情（WB-9）：run_id 反查 {@code task_runs → tasks}。
     *
     * <p>列别名与 {@link #SELECT_RUNS} 完全一致以复用 {@link #toItem(Map)}；
     * {@code t.user_id = ?} + {@code t.is_deleted = 0} 在 SQL 内完成归属过滤，
     * 不存在/越权/软删都得到空行（统一 40401，不枚举）；{@code run_id} 为
     * {@code task_runs} 唯一键，至多一行。</p>
     */
    private static final String SELECT_RUN_BY_ID =
            "SELECT t.id AS task_id, t.parent_task_id, p.agent_id AS parent_agent_id,"
                    + " t.agent_id, a.name AS agent_name, t.status, t.workspace_path,"
                    + " t.result_summary AS summary, r.run_id, r.state AS run_state,"
                    + " r.attempt_no, r.started_at, r.ended_at, r.ended_reason"
                    + " FROM task_runs r"
                    + " JOIN tasks t ON t.id = r.task_id"
                    + " LEFT JOIN tasks p ON p.id = t.parent_task_id"
                    + " LEFT JOIN agent_configs a ON a.id = t.agent_id"
                    + " WHERE r.run_id = ? AND t.user_id = ? AND t.is_deleted = 0"
                    + " LIMIT 1";

    /**
     * run_id 格式（UUID 36 位；生产由 {@code UUID.randomUUID().toString()} 生成）。
     * 非法格式在查库前直接 40001，避免把任意路径段当键查询。
     */
    private static final Pattern RUN_ID_PATTERN = Pattern.compile(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                    + "-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$");

    private final JdbcTemplate jdbcTemplate;

    public AgentRunQueryService(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    /**
     * 任务 AgentRun 读模型（当前登录用户）。
     *
     * @param taskIdRaw 路径参数 {@code task_id}（正整数；非法 40001）
     */
    public AgentRunListData listAgentRuns(String taskIdRaw) {
        return listAgentRuns(requireLoginUserId(), taskIdRaw);
    }

    /** 包内可见便于真库测试绕过 SaToken；归属仍强制校验。 */
    AgentRunListData listAgentRuns(long userId, String taskIdRaw) {
        long taskId = parseTaskId(taskIdRaw);
        requireOwnedTask(userId, taskId);
        List<Map<String, Object>> rows =
                jdbcTemplate.queryForList(SELECT_RUNS, taskId, taskId, userId, taskId);
        List<AgentRunItem> runs = new ArrayList<>(rows.size());
        for (Map<String, Object> row : rows) {
            runs.add(toItem(row));
        }
        return new AgentRunListData(runs);
    }

    /**
     * 单个 AgentRun 详情（当前登录用户，WB-9）。
     *
     * @param runIdRaw 路径参数 {@code agent_run_id}（UUID；非法 40001）
     * @return 与列表同形状的 {@link AgentRunItem}
     */
    public AgentRunItem getAgentRun(String runIdRaw) {
        return getAgentRun(requireLoginUserId(), runIdRaw);
    }

    /** 包内可见便于真库/控制面测试绕过 SaToken；归属仍强制校验。 */
    AgentRunItem getAgentRun(long userId, String runIdRaw) {
        String runId = parseRunId(runIdRaw);
        List<Map<String, Object>> rows =
                jdbcTemplate.queryForList(SELECT_RUN_BY_ID, runId, userId);
        if (rows.isEmpty()) {
            // 不存在/非本人/任务已软删统一 40401（不区分，避免枚举）
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return toItem(rows.get(0));
    }

    // ---------------------------------------------------------------------
    // 行映射
    // ---------------------------------------------------------------------

    private AgentRunItem toItem(Map<String, Object> row) {
        AgentRunItem item = new AgentRunItem();
        item.setAgentRunId(toStringValue(row.get("run_id")));
        item.setTaskId(toLong(row.get("task_id")));
        item.setParentTaskId(toLong(row.get("parent_task_id")));
        item.setParentAgentId(toLong(row.get("parent_agent_id")));
        item.setAgentId(toLong(row.get("agent_id")));
        item.setAgentName(toStringValue(row.get("agent_name")));
        item.setStatus(toStringValue(row.get("status")));
        item.setRunState(toStringValue(row.get("run_state")));
        item.setAttemptNo(toInteger(row.get("attempt_no")));
        item.setStartedAt(toLocalDateTime(row.get("started_at")));
        item.setEndedAt(toLocalDateTime(row.get("ended_at")));
        item.setEndedReason(toStringValue(row.get("ended_reason")));
        item.setWorkspacePath(toStringValue(row.get("workspace_path")));
        item.setSummary(toStringValue(row.get("summary")));
        return item;
    }

    // ---------------------------------------------------------------------
    // 参数与归属
    // ---------------------------------------------------------------------

    /**
     * 校验并规范化 {@code agent_run_id}（包内可见，控制面复用同一口径）。
     *
     * @throws BusinessException 40001 当空/非 UUID 格式
     */
    static String parseRunId(String raw) {
        if (!StringUtils.hasText(raw)) {
            throw invalid("agent_run_id 必须为 UUID");
        }
        String runId = raw.trim();
        if (!RUN_ID_PATTERN.matcher(runId).matches()) {
            throw invalid("agent_run_id 必须为 UUID");
        }
        return runId;
    }

    private static long parseTaskId(String raw) {
        if (!StringUtils.hasText(raw)) {
            throw invalid("task_id 必须为正整数");
        }
        long taskId;
        try {
            taskId = Long.parseLong(raw.trim());
        } catch (NumberFormatException e) {
            throw invalid("task_id 必须为正整数");
        }
        if (taskId <= 0) {
            throw invalid("task_id 必须为正整数");
        }
        return taskId;
    }

    /** 不存在/非本人/已软删统一 40401（不区分，避免枚举）。 */
    private void requireOwnedTask(long userId, long taskId) {
        List<Map<String, Object>> rows = jdbcTemplate.queryForList(SELECT_OWNED_TASK, taskId);
        if (rows.isEmpty() || !isOwned(rows.get(0), userId)) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
    }

    private static boolean isOwned(Map<String, Object> row, long userId) {
        Long ownerId = toLong(row.get("user_id"));
        Integer deleted = toInteger(row.get("is_deleted"));
        return ownerId != null && ownerId == userId && (deleted == null || deleted == 0);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    // ---------------------------------------------------------------------
    // 类型转换（Connector/J 对 DATETIME 可能返回 Timestamp 或 LocalDateTime）
    // ---------------------------------------------------------------------

    private static LocalDateTime toLocalDateTime(Object raw) {
        if (raw instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        if (raw instanceof LocalDateTime localDateTime) {
            return localDateTime;
        }
        return null;
    }

    private static Long toLong(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof Number number) {
            return number.longValue();
        }
        return Long.valueOf(String.valueOf(raw));
    }

    private static Integer toInteger(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof Number number) {
            return number.intValue();
        }
        return Integer.valueOf(String.valueOf(raw));
    }

    private static String toStringValue(Object raw) {
        return raw == null ? null : String.valueOf(raw);
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, message);
    }
}