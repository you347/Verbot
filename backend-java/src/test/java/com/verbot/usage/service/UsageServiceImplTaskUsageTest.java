package com.verbot.usage.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.usage.dto.response.TaskUsageData;
import com.verbot.usage.dto.response.TaskUsageData.ByModel;
import com.verbot.usage.dto.response.TaskUsageData.TopCall;
import com.verbot.usage.dto.response.TaskUsageData.UsageRun;

import cn.dev33.satoken.stp.StpUtil;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link UsageServiceImpl#taskUsage(long, Integer)} 单元测试。
 *
 * <p>纯 Mockito，不连 MySQL/Redis：验证 owner-only 404、top 1..10 边界、按明细计算的
 * totals/runs/cache、context 首末/中位数/增速、工具 success/fail/duplicate、空数据不造行。</p>
 */
@ExtendWith(MockitoExtension.class)
class UsageServiceImplTaskUsageTest {

    private static final long TASK_ID = 42L;

    private static final long USER_ID = 7L;

    private static final LocalDateTime T1 = LocalDateTime.of(2026, 12, 9, 10, 0, 0);
    private static final LocalDateTime T2 = LocalDateTime.of(2026, 12, 9, 10, 5, 0);
    private static final LocalDateTime T3 = LocalDateTime.of(2026, 12, 9, 10, 10, 0);
    private static final LocalDateTime T4 = LocalDateTime.of(2026, 12, 9, 10, 15, 0);

    @Mock
    private JdbcTemplate jdbcTemplate;

    private UsageServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    private final List<CapturedQuery> queries = new ArrayList<>();

    @BeforeEach
    void setUp() {
        service = new UsageServiceImpl(jdbcTemplate);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
        queries.clear();
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private record CapturedQuery(String sql, Object[] args) {
    }

    /** 归属查询：返回给定 token_budget 行；空列表即「不存在/不属于本人/已软删」。 */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void stubTaskQuery(List<Integer> budgets) {
        doAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            RowMapper mapper = invocation.getArgument(1);
            queries.add(new CapturedQuery(sql, varargs(invocation)));
            List<Object> rows = new ArrayList<>();
            for (Integer budget : budgets) {
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("token_budget", budget);
                rows.add(mapper.mapRow(resultSet(row), 0));
            }
            return rows;
        }).when(jdbcTemplate).query(contains("SELECT token_budget"), any(RowMapper.class), any(Object[].class));
    }

    /** llm_usage 明细查询（LEFT JOIN task_runs）。 */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void stubDetailQuery(List<Map<String, Object>> rows) {
        doAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            RowMapper mapper = invocation.getArgument(1);
            queries.add(new CapturedQuery(sql, varargs(invocation)));
            return mapAll(mapper, rows);
        }).when(jdbcTemplate).query(contains("LEFT JOIN task_runs"), any(RowMapper.class), any(Object[].class));
    }

    /** task_steps 工具统计查询。 */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void stubToolQuery(List<Map<String, Object>> rows) {
        doAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            RowMapper mapper = invocation.getArgument(1);
            queries.add(new CapturedQuery(sql, varargs(invocation)));
            return mapAll(mapper, rows);
        }).when(jdbcTemplate).query(contains("FROM task_steps"), any(RowMapper.class), any(Object[].class));
    }

    /** JdbcTemplate 的 {@code Object...} 实参：取原始参数中的最后一个数组。 */
    private static Object[] varargs(org.mockito.invocation.InvocationOnMock invocation) {
        Object[] raw = invocation.getRawArguments();
        Object last = raw.length == 0 ? null : raw[raw.length - 1];
        return last instanceof Object[] array ? array : new Object[0];
    }

    private static List<Object> mapAll(RowMapper<?> mapper, List<Map<String, Object>> rows) throws SQLException {
        List<Object> out = new ArrayList<>();
        for (Map<String, Object> row : rows) {
            out.add(mapper.mapRow(resultSet(row), 0));
        }
        return out;
    }

    private static ResultSet resultSet(Map<String, Object> row) throws SQLException {
        ResultSet rs = mock(ResultSet.class, Mockito.withSettings().lenient());
        for (Map.Entry<String, Object> entry : row.entrySet()) {
            String column = entry.getKey();
            Object value = entry.getValue();
            if (value instanceof Integer intValue) {
                when(rs.getInt(column)).thenReturn(intValue);
            }
            if (value instanceof Long longValue) {
                when(rs.getLong(column)).thenReturn(longValue);
            }
            if (value instanceof Boolean booleanValue) {
                when(rs.getBoolean(column)).thenReturn(booleanValue);
            }
            if (value instanceof String stringValue) {
                when(rs.getString(column)).thenReturn(stringValue);
            }
            if (value instanceof LocalDateTime dateTimeValue) {
                when(rs.getTimestamp(column)).thenReturn(Timestamp.valueOf(dateTimeValue));
            }
            when(rs.getObject(column)).thenReturn(value);
        }
        return rs;
    }

    private static Map<String, Object> detailRow(long id, String runId, String model, Long input, Long output,
                                                 long calls, Long durationMs, boolean success, boolean estimated,
                                                 Long cached, Long cacheCreation, LocalDateTime createdAt,
                                                 Integer attemptNo, LocalDateTime startedAt, LocalDateTime endedAt) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", id);
        row.put("run_id", runId);
        row.put("model_name", model);
        row.put("input_tokens", input);
        row.put("output_tokens", output);
        row.put("llm_calls", calls);
        row.put("duration_ms", durationMs);
        row.put("success", success);
        row.put("is_estimated", estimated);
        row.put("cached_input_tokens", cached);
        row.put("cache_creation_input_tokens", cacheCreation);
        row.put("created_at", createdAt);
        row.put("attempt_no", attemptNo);
        row.put("started_at", startedAt);
        row.put("ended_at", endedAt);
        return row;
    }

    private static Map<String, Object> toolRow(String tool, String params, String status) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("tool_used", tool);
        row.put("input_params", params);
        row.put("status", status);
        return row;
    }

    private CapturedQuery query(String sqlFragment) {
        return queries.stream()
                .filter(q -> q.sql().contains(sqlFragment))
                .findFirst()
                .orElseThrow(() -> new AssertionError("未执行包含 " + sqlFragment + " 的查询"));
    }

    @Test
    @DisplayName("owner-only：任务不存在/不属于本人/已软删 → 404 且不查明细/工具")
    void missingOwnedTaskReturnsNotFound() {
        stubTaskQuery(List.of());

        BusinessException exception = assertThrows(BusinessException.class,
                () -> service.taskUsage(TASK_ID, 3));

        assertEquals(40401, exception.getCode());
        CapturedQuery ownerQuery = query("SELECT token_budget");
        assertTrue(ownerQuery.sql().contains("user_id = ?"));
        assertTrue(ownerQuery.sql().contains("is_deleted = 0"));
        assertEquals(USER_ID, ownerQuery.args()[1]);
        verify(jdbcTemplate, never()).query(contains("LEFT JOIN task_runs"), any(RowMapper.class), any(Object[].class));
        verify(jdbcTemplate, never()).query(contains("FROM task_steps"), any(RowMapper.class), any(Object[].class));
    }

    @Test
    @DisplayName("top 越界（0/11）→ 400 PARAM_INVALID")
    void invalidTopReturnsParamInvalid() {
        stubTaskQuery(List.of(1000));

        assertEquals(40001,
                assertThrows(BusinessException.class, () -> service.taskUsage(TASK_ID, 0)).getCode());
        assertEquals(40001,
                assertThrows(BusinessException.class, () -> service.taskUsage(TASK_ID, 11)).getCode());
    }

    @Test
    @DisplayName("按明细汇总：totals/cache/runs/top/context/tools 全部口径")
    void mapsTotalsRunsContextAndTools() {
        stubTaskQuery(List.of(8000));
        stubDetailQuery(List.of(
                // run r1, attempt 1
                detailRow(1, "r1", "qwen-plus", 100L, 10L, 1, 100L, true, false, 50L, 5L,
                        T1, 1, T1, T2),
                detailRow(2, "r1", "qwen-plus", 200L, 20L, 1, 200L, true, true, null, 5L,
                        T2, 1, T1, T2),
                // run r2, attempt 2
                detailRow(3, "r2", "qwen-turbo", 300L, 30L, 2, null, false, false, 30L, null,
                        T3, 2, T3, T4),
                // 历史行，无 run
                detailRow(4, null, "qwen-turbo", 400L, 40L, 1, 50L, true, false, null, null,
                        T4, null, null, null)));
        stubToolQuery(List.of(
                toolRow("file_search", "{\"q\":\"a\"}", "done"),
                toolRow("file_search", "{\"q\":\"a\"}", "done"),
                toolRow("shell_exec", "{\"cmd\":\"ls\"}", "error"),
                toolRow("shell_exec", "{\"cmd\":\"ls\"}", "error"),
                toolRow("web_search", null, "done"),
                toolRow("web_search", null, "pending")));

        TaskUsageData data = service.taskUsage(TASK_ID, 3);

        // totals
        assertEquals(TASK_ID, data.taskId());
        assertEquals(8000, data.tokenBudget());
        assertEquals(1000, data.inputTokens());
        assertEquals(100, data.outputTokens());
        assertEquals(5, data.llmCalls());
        assertEquals(1, data.estimatedRows());
        assertEquals(200L, data.averageInputTokens());
        assertEquals(80L, data.cachedInputTokens());
        assertEquals(10L, data.cacheCreationInputTokens());
        assertEquals(2, data.cacheReportedRows());
        assertEquals(0.08, data.cacheHitRate(), 1e-9);

        // context: inputs [100,200,300,400] → first/last, median(last 3)=300, growth=(400-100)/3
        assertEquals(100L, data.firstInputTokens());
        assertEquals(400L, data.lastInputTokens());
        assertEquals(300.0, data.recentMedianInputTokens(), 1e-9);
        assertEquals(100.0, data.inputGrowthPerTurn(), 1e-9);

        // runs: attempt 1, 2, null（null 后排）
        assertEquals(3, data.runs().size());
        UsageRun run1 = data.runs().get(0);
        assertEquals("r1", run1.runId());
        assertEquals(1, run1.attemptNo());
        assertEquals(300, run1.inputTokens());
        assertEquals(30, run1.outputTokens());
        assertEquals(2, run1.llmCalls());
        assertEquals(1, run1.estimatedRows());
        assertEquals(150L, run1.averageInputTokens());
        assertEquals(50L, run1.cachedInputTokens());
        assertEquals(1, run1.cacheReportedRows());
        assertEquals(50.0 / 300, run1.cacheHitRate(), 1e-9);
        assertEquals(T1, run1.startedAt());
        assertEquals(T2, run1.endedAt());

        UsageRun run2 = data.runs().get(1);
        assertEquals("r2", run2.runId());
        assertEquals(2, run2.attemptNo());
        assertEquals(300, run2.inputTokens());
        assertEquals(2, run2.llmCalls());
        assertEquals(30L, run2.cachedInputTokens());
        assertEquals(0.1, run2.cacheHitRate(), 1e-9);

        UsageRun legacy = data.runs().get(2);
        assertNull(legacy.runId());
        assertNull(legacy.attemptNo());
        assertEquals(400, legacy.inputTokens());
        assertEquals(1, legacy.llmCalls());
        assertNull(legacy.cachedInputTokens());
        assertEquals(0, legacy.cacheReportedRows());
        assertNull(legacy.cacheHitRate());
        assertNull(legacy.startedAt());
        assertNull(legacy.endedAt());

        // top_calls: input desc → 400(null run),300(r2),200(r1)
        assertEquals(3, data.topCalls().size());
        assertEquals(4, data.topCalls().get(0).id());
        assertNull(data.topCalls().get(0).runId());
        assertEquals(400, data.topCalls().get(0).inputTokens());
        assertEquals(3, data.topCalls().get(1).id());
        assertEquals("r2", data.topCalls().get(1).runId());
        assertFalse(data.topCalls().get(1).success());
        assertEquals(2, data.topCalls().get(2).id());
        assertEquals("r1", data.topCalls().get(2).runId());
        assertTrue(data.topCalls().get(2).isEstimated());
        assertEquals("qwen-plus", data.topCalls().get(2).modelName());

        // by_model: qwen-turbo(770) > qwen-plus(330)
        assertEquals(2, data.byModel().size());
        ByModel turbo = data.byModel().get(0);
        assertEquals("qwen-turbo", turbo.modelName());
        assertEquals(700, turbo.inputTokens());
        assertEquals(70, turbo.outputTokens());
        assertEquals(3, turbo.llmCalls());
        assertEquals(0, turbo.estimatedRows());
        ByModel plus = data.byModel().get(1);
        assertEquals("qwen-plus", plus.modelName());
        assertEquals(300, plus.inputTokens());
        assertEquals(2, plus.llmCalls());
        assertEquals(1, plus.estimatedRows());

        // tools: 6 calls, done=3, error=2, duplicates=(2-1)+(2-1)+(2-1)=3
        assertEquals(6, data.toolCalls());
        assertEquals(3, data.toolSuccess());
        assertEquals(2, data.toolFailed());
        assertEquals(3, data.duplicateToolCalls());

        // SQL 口径：明细按时间排序、不含 prompt 正文
        CapturedQuery detail = query("LEFT JOIN task_runs");
        assertTrue(detail.sql().contains("ORDER BY u.created_at ASC, u.id ASC"));
        assertFalse(detail.sql().toLowerCase().contains("prompt"));
        assertTrue(query("FROM task_steps").sql().contains("tool_used IS NOT NULL"));
    }

    @Test
    @DisplayName("top 缺省=LIMIT 3；top=1/10 在明细上截断")
    void defaultAndBoundaryTopValues() {
        stubTaskQuery(List.of(1));
        stubDetailQuery(List.of(
                detailRow(1, null, "m", 100L, 1L, 1, null, true, false, null, null, T1, null, null, null),
                detailRow(2, null, "m", 200L, 1L, 1, null, true, false, null, null, T2, null, null, null),
                detailRow(3, null, "m", 300L, 1L, 1, null, true, false, null, null, T3, null, null, null),
                detailRow(4, null, "m", 400L, 1L, 1, null, true, false, null, null, T4, null, null, null)));
        stubToolQuery(List.of());

        assertEquals(3, service.taskUsage(TASK_ID, null).topCalls().size());
        assertEquals(1, service.taskUsage(TASK_ID, 1).topCalls().size());
        assertEquals(4, service.taskUsage(TASK_ID, 10).topCalls().size());
    }

    @Test
    @DisplayName("context 只取非 null input：首末跳过 null，偶数样本取中间两值平均")
    void contextIgnoresNullInputsAndEvenMedian() {
        stubTaskQuery(List.of(500));
        stubDetailQuery(List.of(
                detailRow(1, null, "m", 100L, 1L, 1, null, true, false, null, null, T1, null, null, null),
                detailRow(2, null, "m", null, 1L, 1, null, true, false, null, null, T2, null, null, null),
                detailRow(3, null, "m", 300L, 1L, 1, null, true, false, null, null, T3, null, null, null)));
        stubToolQuery(List.of());

        TaskUsageData data = service.taskUsage(TASK_ID, 3);

        assertEquals(400, data.inputTokens()); // 只累加非 null：100 + 300
        assertEquals(100L, data.firstInputTokens());
        assertEquals(300L, data.lastInputTokens());
        assertEquals(200.0, data.recentMedianInputTokens(), 1e-9); // [100,300] 偶数中位
        assertEquals(200.0, data.inputGrowthPerTurn(), 1e-9); // (300-100)/(2-1)
    }

    @Test
    @DisplayName("空数据：totals=0、列表空、context/cache 全 null，不造行")
    void emptyUsageReturnsZerosAndEmptyLists() {
        stubTaskQuery(java.util.Collections.<Integer>singletonList(null));
        stubDetailQuery(List.of());
        stubToolQuery(List.of());

        TaskUsageData data = service.taskUsage(TASK_ID, 3);

        assertNull(data.tokenBudget());
        assertEquals(0, data.inputTokens());
        assertEquals(0, data.outputTokens());
        assertEquals(0, data.llmCalls());
        assertEquals(0, data.estimatedRows());
        assertNull(data.averageInputTokens());
        assertNull(data.cachedInputTokens());
        assertNull(data.cacheCreationInputTokens());
        assertEquals(0, data.cacheReportedRows());
        assertNull(data.cacheHitRate());
        assertNull(data.recentMedianInputTokens());
        assertNull(data.firstInputTokens());
        assertNull(data.lastInputTokens());
        assertNull(data.inputGrowthPerTurn());
        assertEquals(0, data.toolCalls());
        assertEquals(0, data.toolSuccess());
        assertEquals(0, data.toolFailed());
        assertEquals(0, data.duplicateToolCalls());
        assertTrue(data.topCalls().isEmpty());
        assertTrue(data.runs().isEmpty());
        assertTrue(data.byModel().isEmpty());
    }
}