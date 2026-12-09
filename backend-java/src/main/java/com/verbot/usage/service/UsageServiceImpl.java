package com.verbot.usage.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.usage.dto.response.TaskUsageData;
import com.verbot.usage.dto.response.TaskUsageData.ByModel;
import com.verbot.usage.dto.response.TaskUsageData.TopCall;
import com.verbot.usage.dto.response.UsageSummaryData;
import com.verbot.usage.dto.response.UsageSummaryData.UsageByAgent;
import com.verbot.usage.dto.response.UsageSummaryData.UsageByDay;
import com.verbot.usage.dto.response.UsageSummaryData.UsageByModel;
import com.verbot.usage.dto.response.UsageSummaryData.UsageTotal;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

/**
 * 用量统计实现：直接对 {@code llm_usage} 做 SQL 聚合。
 *
 * <p>为什么用 JdbcTemplate 而不是 MyBatis-Plus：这是纯聚合查询（SUM + GROUP BY + 日期截断），
 * 走实体映射反而要把聚合结果硬塞进实体字段，读起来更绕。SQL 是这段逻辑最准确的表达。</p>
 *
 * <p><b>隔离边界</b>：{@code llm_usage.user_id} 可空（早期回调不传）。因此过滤条件是
 * 「本人记录」OR「无归属但 Agent 属于本人」，既不漏本地历史，也不把别人的用量算进来。</p>
 */
@Service
public class UsageServiceImpl implements UsageService {

    private static final int DEFAULT_DAYS = 7;

    private static final int MAX_DAYS = 90;

    private static final int DEFAULT_TOP_CALLS = 3;

    private static final int MIN_TOP_CALLS = 1;

    private static final int MAX_TOP_CALLS = 10;

    /** 归属过滤：本人，或（无 user_id 但 Agent 归本人）。参数顺序：userId, userId。 */
    private static final String OWNER_FILTER =
            "(u.user_id = ? OR (u.user_id IS NULL AND u.agent_id IN "
                    + "(SELECT id FROM agent_configs WHERE user_id = ? AND is_deleted = 0)))";

    private final JdbcTemplate jdbcTemplate;

    public UsageServiceImpl(JdbcTemplate jdbcTemplate) {
        this.jdbcTemplate = jdbcTemplate;
    }

    @Override
    public UsageSummaryData summary(int days, Long agentId) {
        long userId = requireLoginUserId();
        int window = normalizeDays(days);

        // 指定了不属于本人的 Agent：返回空，而不是把别人的用量当成"筛选结果"
        if (agentId != null && !ownsAgent(userId, agentId)) {
            return empty(window);
        }

        List<Object> params = new ArrayList<>();
        params.add(window);
        params.add(userId);
        params.add(userId);
        String agentClause = "";
        if (agentId != null) {
            agentClause = " AND u.agent_id = ?";
            params.add(agentId);
        }
        String where = " WHERE u.created_at >= DATE_SUB(NOW(), INTERVAL ? DAY) AND " + OWNER_FILTER + agentClause;

        UsageTotal total = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(u.input_tokens),0) AS input_tokens,"
                        + " COALESCE(SUM(u.output_tokens),0) AS output_tokens,"
                        + " COALESCE(SUM(u.llm_calls),0) AS llm_calls,"
                        + " COALESCE(SUM(u.is_estimated),0) AS estimated_rows"
                        + " FROM llm_usage u" + where,
                (rs, rowNum) -> new UsageTotal(
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls"),
                        rs.getLong("estimated_rows")),
                params.toArray());

        List<UsageByAgent> byAgent = jdbcTemplate.query(
                "SELECT u.agent_id, COALESCE(a.name, '未命名 Agent') AS agent_name,"
                        + " COALESCE(SUM(u.input_tokens),0) AS input_tokens,"
                        + " COALESCE(SUM(u.output_tokens),0) AS output_tokens,"
                        + " COALESCE(SUM(u.llm_calls),0) AS llm_calls"
                        + " FROM llm_usage u LEFT JOIN agent_configs a ON a.id = u.agent_id" + where
                        + " GROUP BY u.agent_id, a.name"
                        + " ORDER BY (COALESCE(SUM(u.input_tokens),0) + COALESCE(SUM(u.output_tokens),0)) DESC",
                (rs, rowNum) -> new UsageByAgent(
                        rs.getObject("agent_id") == null ? null : rs.getLong("agent_id"),
                        rs.getString("agent_name"),
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls")),
                params.toArray());

        List<UsageByModel> byModel = jdbcTemplate.query(
                "SELECT u.model_name,"
                        + " COALESCE(SUM(u.input_tokens),0) AS input_tokens,"
                        + " COALESCE(SUM(u.output_tokens),0) AS output_tokens,"
                        + " COALESCE(SUM(u.llm_calls),0) AS llm_calls"
                        + " FROM llm_usage u" + where
                        + " GROUP BY u.model_name"
                        + " ORDER BY (COALESCE(SUM(u.input_tokens),0) + COALESCE(SUM(u.output_tokens),0)) DESC",
                (rs, rowNum) -> new UsageByModel(
                        rs.getString("model_name"),
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls")),
                params.toArray());

        List<UsageByDay> byDay = jdbcTemplate.query(
                "SELECT DATE_FORMAT(u.created_at, '%Y-%m-%d') AS d,"
                        + " COALESCE(SUM(u.input_tokens),0) AS input_tokens,"
                        + " COALESCE(SUM(u.output_tokens),0) AS output_tokens,"
                        + " COALESCE(SUM(u.llm_calls),0) AS llm_calls"
                        + " FROM llm_usage u" + where
                        + " GROUP BY d ORDER BY d",
                (rs, rowNum) -> new UsageByDay(
                        rs.getString("d"),
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls")),
                params.toArray());

        return new UsageSummaryData(window, total, byAgent, byModel, byDay);
    }

    @Override
    public TaskUsageData taskUsage(long taskId, Integer top) {
        long userId = requireLoginUserId();

        // owner-only：不存在 / 不属于本人 / 已软删统一 404，不枚举他人任务
        List<Integer> budgets = jdbcTemplate.query(
                "SELECT token_budget FROM tasks WHERE id = ? AND user_id = ? AND is_deleted = 0",
                (rs, rowNum) -> {
                    Object raw = rs.getObject("token_budget");
                    return raw == null ? null : ((Number) raw).intValue();
                },
                taskId, userId);
        if (budgets.isEmpty()) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        Integer tokenBudget = budgets.get(0);

        int limit = normalizeTop(top);

        Totals totals = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(input_tokens),0) AS input_tokens,"
                        + " COALESCE(SUM(output_tokens),0) AS output_tokens,"
                        + " COALESCE(SUM(llm_calls),0) AS llm_calls,"
                        + " COALESCE(SUM(is_estimated),0) AS estimated_rows,"
                        + " CASE WHEN COUNT(cached_input_tokens) = 0 THEN NULL"
                        + " ELSE SUM(cached_input_tokens) END AS cached_input_tokens,"
                        + " CASE WHEN COUNT(cache_creation_input_tokens) = 0 THEN NULL"
                        + " ELSE SUM(cache_creation_input_tokens) END AS cache_creation_input_tokens"
                        + " FROM llm_usage WHERE task_id = ?",
                (rs, rowNum) -> new Totals(
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls"),
                        rs.getLong("estimated_rows"),
                        nullableLong(rs, "cached_input_tokens"),
                        nullableLong(rs, "cache_creation_input_tokens")),
                taskId);
        if (totals == null) {
            totals = new Totals(0, 0, 0, 0, null, null);
        }

        List<TopCall> topCalls = jdbcTemplate.query(
                "SELECT id, model_name,"
                        + " COALESCE(input_tokens,0) AS input_tokens,"
                        + " COALESCE(output_tokens,0) AS output_tokens,"
                        + " llm_calls, duration_ms, success, is_estimated,"
                        + " cached_input_tokens, created_at"
                        + " FROM llm_usage WHERE task_id = ?"
                        + " ORDER BY COALESCE(input_tokens,0) DESC, id ASC LIMIT ?",
                (rs, rowNum) -> new TopCall(
                        rs.getLong("id"),
                        rs.getString("model_name"),
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls"),
                        nullableLong(rs, "duration_ms"),
                        rs.getBoolean("success"),
                        rs.getBoolean("is_estimated"),
                        nullableLong(rs, "cached_input_tokens"),
                        toLocalDateTime(rs.getTimestamp("created_at"))),
                taskId, limit);

        List<ByModel> byModel = jdbcTemplate.query(
                "SELECT model_name,"
                        + " COALESCE(SUM(input_tokens),0) AS input_tokens,"
                        + " COALESCE(SUM(output_tokens),0) AS output_tokens,"
                        + " COALESCE(SUM(llm_calls),0) AS llm_calls,"
                        + " COALESCE(SUM(is_estimated),0) AS estimated_rows"
                        + " FROM llm_usage WHERE task_id = ?"
                        + " GROUP BY model_name"
                        + " ORDER BY (COALESCE(SUM(input_tokens),0)"
                        + " + COALESCE(SUM(output_tokens),0)) DESC, model_name ASC",
                (rs, rowNum) -> new ByModel(
                        rs.getString("model_name"),
                        rs.getLong("input_tokens"),
                        rs.getLong("output_tokens"),
                        rs.getLong("llm_calls"),
                        rs.getLong("estimated_rows")),
                taskId);

        Long averageInputTokens = totals.llmCalls() == 0
                ? null
                : Math.round((double) totals.inputTokens() / totals.llmCalls());

        return new TaskUsageData(
                taskId,
                tokenBudget,
                totals.inputTokens(),
                totals.outputTokens(),
                totals.llmCalls(),
                totals.estimatedRows(),
                averageInputTokens,
                totals.cachedInputTokens(),
                totals.cacheCreationInputTokens(),
                topCalls,
                byModel);
    }

    /** 聚合中间值（缓存字段保留 null 语义：全未上报 ≠ 0）。 */
    private record Totals(
            long inputTokens,
            long outputTokens,
            long llmCalls,
            long estimatedRows,
            Long cachedInputTokens,
            Long cacheCreationInputTokens) {
    }

    private static Long nullableLong(ResultSet rs, String column) throws SQLException {
        Object raw = rs.getObject(column);
        return raw == null ? null : ((Number) raw).longValue();
    }

    private static LocalDateTime toLocalDateTime(Timestamp timestamp) {
        return timestamp == null ? null : timestamp.toLocalDateTime();
    }

    private int normalizeTop(Integer top) {
        if (top == null) {
            return DEFAULT_TOP_CALLS;
        }
        if (top < MIN_TOP_CALLS || top > MAX_TOP_CALLS) {
            throw new BusinessException(ResultCode.PARAM_INVALID);
        }
        return top;
    }

    private boolean ownsAgent(long userId, long agentId) {
        Integer count = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM agent_configs WHERE id = ? AND user_id = ? AND is_deleted = 0",
                Integer.class, agentId, userId);
        return count != null && count > 0;
    }

    private UsageSummaryData empty(int window) {
        return new UsageSummaryData(
                window,
                new UsageTotal(0, 0, 0, 0),
                List.of(), List.of(), List.of());
    }

    private int normalizeDays(int days) {
        if (days < 1) {
            return DEFAULT_DAYS;
        }
        return Math.min(days, MAX_DAYS);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
