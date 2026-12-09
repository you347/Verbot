package com.verbot.usage.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.usage.dto.response.TaskUsageData;
import com.verbot.usage.dto.response.TaskUsageData.ByModel;
import com.verbot.usage.dto.response.TaskUsageData.TopCall;
import com.verbot.usage.dto.response.TaskUsageData.UsageRun;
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
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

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

        // 明细：按时间顺序读取；LEFT JOIN task_runs 取 attempt/时间区间（run_id 为 null 时不匹配）
        List<UsageDetail> details = jdbcTemplate.query(
                "SELECT u.id, u.run_id, u.model_name, u.input_tokens, u.output_tokens, u.llm_calls,"
                        + " u.duration_ms, u.success, u.is_estimated, u.cached_input_tokens,"
                        + " u.cache_creation_input_tokens, u.created_at,"
                        + " r.attempt_no, r.started_at, r.ended_at"
                        + " FROM llm_usage u LEFT JOIN task_runs r ON r.run_id = u.run_id"
                        + " WHERE u.task_id = ?"
                        + " ORDER BY u.created_at ASC, u.id ASC",
                (rs, rowNum) -> new UsageDetail(
                        rs.getLong("id"),
                        rs.getString("run_id"),
                        rs.getString("model_name"),
                        nullableLong(rs, "input_tokens"),
                        nullableLong(rs, "output_tokens"),
                        rs.getLong("llm_calls"),
                        nullableLong(rs, "duration_ms"),
                        rs.getBoolean("success"),
                        rs.getBoolean("is_estimated"),
                        nullableLong(rs, "cached_input_tokens"),
                        nullableLong(rs, "cache_creation_input_tokens"),
                        toLocalDateTime(rs.getTimestamp("created_at")),
                        nullableInteger(rs, "attempt_no"),
                        toLocalDateTime(rs.getTimestamp("started_at")),
                        toLocalDateTime(rs.getTimestamp("ended_at"))),
                taskId);

        // 合计（缓存字段保留 null 语义：全未上报 ≠ 0）
        long inputTokens = 0;
        long outputTokens = 0;
        long llmCalls = 0;
        long estimatedRows = 0;
        long cachedSum = 0;
        long cacheCreationSum = 0;
        long cacheReportedRows = 0;
        boolean anyCached = false;
        boolean anyCacheCreation = false;
        for (UsageDetail d : details) {
            if (d.inputTokens() != null) {
                inputTokens += d.inputTokens();
            }
            if (d.outputTokens() != null) {
                outputTokens += d.outputTokens();
            }
            llmCalls += d.llmCalls();
            if (d.isEstimated()) {
                estimatedRows++;
            }
            if (d.cachedInputTokens() != null) {
                anyCached = true;
                cacheReportedRows++;
                cachedSum += d.cachedInputTokens();
            }
            if (d.cacheCreationInputTokens() != null) {
                anyCacheCreation = true;
                cacheCreationSum += d.cacheCreationInputTokens();
            }
        }
        Long cachedInputTokens = anyCached ? cachedSum : null;
        Long cacheCreationInputTokens = anyCacheCreation ? cacheCreationSum : null;
        Double cacheHitRate = (anyCached && inputTokens > 0)
                ? (double) cachedSum / inputTokens : null;
        Long averageInputTokens = llmCalls == 0
                ? null : Math.round((double) inputTokens / llmCalls);

        // top_calls：按 input_tokens 倒序、同值按 id 升序取前 top 条
        List<UsageDetail> ordered = new ArrayList<>(details);
        ordered.sort(Comparator
                .comparingLong((UsageDetail d) -> d.inputTokens() == null ? 0L : d.inputTokens())
                .reversed()
                .thenComparingLong(UsageDetail::id));
        List<TopCall> topCalls = new ArrayList<>();
        for (int i = 0; i < ordered.size() && i < limit; i++) {
            UsageDetail d = ordered.get(i);
            topCalls.add(new TopCall(
                    d.id(),
                    d.runId(),
                    d.modelName(),
                    d.inputTokens() == null ? 0 : d.inputTokens(),
                    d.outputTokens() == null ? 0 : d.outputTokens(),
                    d.llmCalls(),
                    d.durationMs(),
                    d.success(),
                    d.isEstimated(),
                    d.cachedInputTokens(),
                    d.createdAt()));
        }

        // runs：按 run_id 分组（LinkedHashMap 保持首次出现顺序），attempt/时间来自 task_runs
        Map<String, RunAccum> runMap = new LinkedHashMap<>();
        for (UsageDetail d : details) {
            runMap.computeIfAbsent(d.runId(),
                            key -> new RunAccum(d.runId(), d.attemptNo(), d.startedAt(), d.endedAt()))
                    .add(d);
        }
        List<UsageRun> runs = new ArrayList<>();
        for (RunAccum acc : runMap.values()) {
            runs.add(acc.toUsageRun());
        }
        // attempt_no 升序，null 后排；稳定排序保证同 attempt/全 null 时保留首次出现顺序
        runs.sort(Comparator.comparing(UsageRun::attemptNo,
                Comparator.nullsLast(Comparator.naturalOrder())));

        // by_model：按模型分组，按总 token 倒序、同值按模型名升序
        Map<String, ByModelAccum> modelMap = new LinkedHashMap<>();
        for (UsageDetail d : details) {
            modelMap.computeIfAbsent(d.modelName(), ByModelAccum::new).add(d);
        }
        List<ByModel> byModel = new ArrayList<>();
        for (ByModelAccum acc : modelMap.values()) {
            byModel.add(acc.toByModel());
        }
        byModel.sort(Comparator
                .comparingLong((ByModel m) -> m.inputTokens() + m.outputTokens())
                .reversed()
                .thenComparing(ByModel::modelName));

        // 上下文指标：只取非 null input，按时间顺序
        List<Long> inputs = new ArrayList<>();
        for (UsageDetail d : details) {
            if (d.inputTokens() != null) {
                inputs.add(d.inputTokens());
            }
        }
        Long firstInputTokens = inputs.isEmpty() ? null : inputs.get(0);
        Long lastInputTokens = inputs.isEmpty() ? null : inputs.get(inputs.size() - 1);
        Double recentMedianInputTokens = medianOfLast(inputs, 3);
        Double inputGrowthPerTurn = null;
        if (inputs.size() >= 2) {
            long delta = inputs.get(inputs.size() - 1) - inputs.get(0);
            inputGrowthPerTurn = (double) delta / (inputs.size() - 1);
        }

        // 工具统计：只读 task_steps 计量字段，不返回参数正文
        List<ToolStep> steps = jdbcTemplate.query(
                "SELECT tool_used, input_params, status FROM task_steps"
                        + " WHERE task_id = ? AND tool_used IS NOT NULL",
                (rs, rowNum) -> new ToolStep(
                        rs.getString("tool_used"),
                        rs.getString("input_params"),
                        rs.getString("status")),
                taskId);
        long toolCalls = steps.size();
        long toolSuccess = 0;
        long toolFailed = 0;
        Map<ToolKey, Integer> toolGroups = new HashMap<>();
        for (ToolStep step : steps) {
            if ("done".equals(step.status())) {
                toolSuccess++;
            } else if ("error".equals(step.status())) {
                toolFailed++;
            }
            toolGroups.merge(new ToolKey(step.toolUsed(), step.inputParams()), 1, Integer::sum);
        }
        long duplicateToolCalls = 0;
        for (Integer count : toolGroups.values()) {
            if (count > 1) {
                duplicateToolCalls += count - 1;
            }
        }

        return new TaskUsageData(
                taskId,
                tokenBudget,
                inputTokens,
                outputTokens,
                llmCalls,
                estimatedRows,
                averageInputTokens,
                cachedInputTokens,
                cacheCreationInputTokens,
                cacheReportedRows,
                cacheHitRate,
                toolCalls,
                toolSuccess,
                toolFailed,
                duplicateToolCalls,
                recentMedianInputTokens,
                firstInputTokens,
                lastInputTokens,
                inputGrowthPerTurn,
                topCalls,
                runs,
                byModel);
    }

    /** llm_usage 明细行（LEFT JOIN task_runs 取 attempt 与时间区间）。 */
    private record UsageDetail(
            long id,
            String runId,
            String modelName,
            Long inputTokens,
            Long outputTokens,
            long llmCalls,
            Long durationMs,
            boolean success,
            boolean isEstimated,
            Long cachedInputTokens,
            Long cacheCreationInputTokens,
            LocalDateTime createdAt,
            Integer attemptNo,
            LocalDateTime startedAt,
            LocalDateTime endedAt) {
    }

    /** task_steps 工具计量行（不含参数/结果正文）。 */
    private record ToolStep(String toolUsed, String inputParams, String status) {
    }

    /** 工具重复分组键：(tool_used, input_params)；input_params 为 null 时按 null 分组。 */
    private record ToolKey(String tool, String params) {
    }

    /** 单个 run 的累加器；run_id 可为 null（历史行）。 */
    private static final class RunAccum {
        private final String runId;
        private final Integer attemptNo;
        private final LocalDateTime startedAt;
        private final LocalDateTime endedAt;
        private long inputTokens;
        private long outputTokens;
        private long llmCalls;
        private long estimatedRows;
        private long cachedSum;
        private long cacheReportedRows;
        private boolean anyCached;

        private RunAccum(String runId, Integer attemptNo, LocalDateTime startedAt, LocalDateTime endedAt) {
            this.runId = runId;
            this.attemptNo = attemptNo;
            this.startedAt = startedAt;
            this.endedAt = endedAt;
        }

        private void add(UsageDetail d) {
            if (d.inputTokens() != null) {
                inputTokens += d.inputTokens();
            }
            if (d.outputTokens() != null) {
                outputTokens += d.outputTokens();
            }
            llmCalls += d.llmCalls();
            if (d.isEstimated()) {
                estimatedRows++;
            }
            if (d.cachedInputTokens() != null) {
                anyCached = true;
                cacheReportedRows++;
                cachedSum += d.cachedInputTokens();
            }
        }

        private UsageRun toUsageRun() {
            Long average = llmCalls == 0 ? null : Math.round((double) inputTokens / llmCalls);
            Long cached = anyCached ? cachedSum : null;
            Double hitRate = (anyCached && inputTokens > 0) ? (double) cachedSum / inputTokens : null;
            return new UsageRun(runId, attemptNo, inputTokens, outputTokens, llmCalls,
                    estimatedRows, average, cached, cacheReportedRows, hitRate, startedAt, endedAt);
        }
    }

    /** 按模型累加器。 */
    private static final class ByModelAccum {
        private final String modelName;
        private long inputTokens;
        private long outputTokens;
        private long llmCalls;
        private long estimatedRows;

        private ByModelAccum(String modelName) {
            this.modelName = modelName;
        }

        private void add(UsageDetail d) {
            if (d.inputTokens() != null) {
                inputTokens += d.inputTokens();
            }
            if (d.outputTokens() != null) {
                outputTokens += d.outputTokens();
            }
            llmCalls += d.llmCalls();
            if (d.isEstimated()) {
                estimatedRows++;
            }
        }

        private ByModel toByModel() {
            return new ByModel(modelName, inputTokens, outputTokens, llmCalls, estimatedRows);
        }
    }

    /** 最后 window 条值的中位数（偶数取中间两值平均）；无值返回 null。 */
    private static Double medianOfLast(List<Long> values, int window) {
        if (values.isEmpty()) {
            return null;
        }
        int from = Math.max(0, values.size() - window);
        List<Long> tail = new ArrayList<>(values.subList(from, values.size()));
        Collections.sort(tail);
        int mid = tail.size() / 2;
        if (tail.size() % 2 == 1) {
            return (double) tail.get(mid);
        }
        return (tail.get(mid - 1) + tail.get(mid)) / 2.0;
    }

    private static Long nullableLong(ResultSet rs, String column) throws SQLException {
        Object raw = rs.getObject(column);
        return raw == null ? null : ((Number) raw).longValue();
    }

    private static Integer nullableInteger(ResultSet rs, String column) throws SQLException {
        Object raw = rs.getObject(column);
        return raw == null ? null : ((Number) raw).intValue();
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
