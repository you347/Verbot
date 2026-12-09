package com.verbot.usage.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.usage.dto.response.TaskUsageData;
import com.verbot.usage.dto.response.TaskUsageData.ByModel;
import com.verbot.usage.dto.response.TaskUsageData.TopCall;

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
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link UsageServiceImpl#taskUsage(long, Integer)} 单元测试。
 *
 * <p>纯 Mockito，不连 MySQL/Redis：验证 owner-only 404、top 1..10 边界、SUM 与 average 口径、
 * 缓存全 NULL 保持 null、top_calls/by_model 映射、空数据不造行。</p>
 */
@ExtendWith(MockitoExtension.class)
class UsageServiceImplTaskUsageTest {

    private static final long TASK_ID = 42L;

    private static final long USER_ID = 7L;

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

    /** 合计查询：返回给定聚合行。 */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void stubTotalsQuery(Map<String, Object> totalsRow) {
        doAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            RowMapper mapper = invocation.getArgument(1);
            queries.add(new CapturedQuery(sql, varargs(invocation)));
            return mapper.mapRow(resultSet(totalsRow), 0);
        }).when(jdbcTemplate).queryForObject(anyString(), any(RowMapper.class), any(Object[].class));
    }

    /** top_calls 查询（ORDER BY ... LIMIT ?）。 */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void stubTopCallsQuery(List<Map<String, Object>> rows) {
        doAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            RowMapper mapper = invocation.getArgument(1);
            queries.add(new CapturedQuery(sql, varargs(invocation)));
            return mapAll(mapper, rows);
        }).when(jdbcTemplate).query(contains("LIMIT ?"), any(RowMapper.class), any(Object[].class));
    }

    /** by_model 查询（GROUP BY model_name）。 */
    @SuppressWarnings({"unchecked", "rawtypes"})
    private void stubByModelQuery(List<Map<String, Object>> rows) {
        doAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            RowMapper mapper = invocation.getArgument(1);
            queries.add(new CapturedQuery(sql, varargs(invocation)));
            return mapAll(mapper, rows);
        }).when(jdbcTemplate).query(contains("GROUP BY model_name"), any(RowMapper.class), any(Object[].class));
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

    private static Map<String, Object> totalsRow(long input, long output, long calls, long estimated,
                                                 Long cached, Long cacheCreation) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("input_tokens", input);
        row.put("output_tokens", output);
        row.put("llm_calls", calls);
        row.put("estimated_rows", estimated);
        row.put("cached_input_tokens", cached);
        row.put("cache_creation_input_tokens", cacheCreation);
        return row;
    }

    private static Map<String, Object> topCallRow(long id, String model, long input, long output,
                                                  long calls, Long durationMs, boolean success,
                                                  boolean estimated, Long cached, LocalDateTime createdAt) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", id);
        row.put("model_name", model);
        row.put("input_tokens", input);
        row.put("output_tokens", output);
        row.put("llm_calls", calls);
        row.put("duration_ms", durationMs);
        row.put("success", success);
        row.put("is_estimated", estimated);
        row.put("cached_input_tokens", cached);
        row.put("created_at", createdAt);
        return row;
    }

    private static Map<String, Object> byModelRow(String model, long input, long output,
                                                  long calls, long estimated) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("model_name", model);
        row.put("input_tokens", input);
        row.put("output_tokens", output);
        row.put("llm_calls", calls);
        row.put("estimated_rows", estimated);
        return row;
    }

    private CapturedQuery query(String sqlFragment) {
        return queries.stream()
                .filter(q -> q.sql().contains(sqlFragment))
                .findFirst()
                .orElseThrow(() -> new AssertionError("未执行包含 " + sqlFragment + " 的查询"));
    }

    @Test
    @DisplayName("owner-only：任务不存在/不属于本人/已软删 → 404 且不查 llm_usage")
    void missingOwnedTaskReturnsNotFound() {
        stubTaskQuery(List.of());

        BusinessException exception = assertThrows(BusinessException.class,
                () -> service.taskUsage(TASK_ID, 3));

        assertEquals(40401, exception.getCode());
        CapturedQuery ownerQuery = query("SELECT token_budget");
        assertTrue(ownerQuery.sql().contains("user_id = ?"));
        assertTrue(ownerQuery.sql().contains("is_deleted = 0"));
        assertEquals(USER_ID, ownerQuery.args()[1]);
        verify(jdbcTemplate, never()).queryForObject(anyString(), any(RowMapper.class), any(Object[].class));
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
    @DisplayName("汇总映射：SUM、average=round(input/calls)、缓存合计、top 与 by_model 映射")
    void mapsTotalsTopCallsAndByModel() {
        stubTaskQuery(List.of(8000));
        stubTotalsQuery(totalsRow(1200, 300, 5, 1, 400L, 200L));
        stubTopCallsQuery(List.of(
                topCallRow(11, "qwen-plus", 900, 200, 3, 850L, true, true, null,
                        LocalDateTime.of(2026, 12, 9, 10, 30, 15)),
                topCallRow(9, "qwen-turbo", 300, 100, 2, null, false, false, 120L,
                        LocalDateTime.of(2026, 12, 9, 10, 31, 0))));
        stubByModelQuery(List.of(
                byModelRow("qwen-plus", 900, 200, 3, 1),
                byModelRow("qwen-turbo", 300, 100, 2, 0)));

        TaskUsageData data = service.taskUsage(TASK_ID, 5);

        assertEquals(TASK_ID, data.taskId());
        assertEquals(8000, data.tokenBudget());
        assertEquals(1200, data.inputTokens());
        assertEquals(300, data.outputTokens());
        assertEquals(5, data.llmCalls());
        assertEquals(1, data.estimatedRows());
        assertEquals(240L, data.averageInputTokens());
        assertEquals(400L, data.cachedInputTokens());
        assertEquals(200L, data.cacheCreationInputTokens());

        assertEquals(2, data.topCalls().size());
        TopCall first = data.topCalls().get(0);
        assertEquals(11, first.id());
        assertEquals("qwen-plus", first.modelName());
        assertEquals(900, first.inputTokens());
        assertEquals(200, first.outputTokens());
        assertEquals(3, first.llmCalls());
        assertEquals(850L, first.durationMs());
        assertTrue(first.success());
        assertTrue(first.isEstimated());
        assertNull(first.cachedInputTokens());
        assertEquals(LocalDateTime.of(2026, 12, 9, 10, 30, 15), first.createdAt());

        TopCall second = data.topCalls().get(1);
        assertNull(second.durationMs());
        assertFalse(second.success());
        assertFalse(second.isEstimated());
        assertEquals(120L, second.cachedInputTokens());

        assertEquals(2, data.byModel().size());
        ByModel model = data.byModel().get(0);
        assertEquals("qwen-plus", model.modelName());
        assertEquals(900, model.inputTokens());
        assertEquals(200, model.outputTokens());
        assertEquals(3, model.llmCalls());
        assertEquals(1, model.estimatedRows());

        CapturedQuery topQuery = query("LIMIT ?");
        assertTrue(topQuery.sql().contains("ORDER BY COALESCE(input_tokens,0) DESC, id ASC"));
        assertFalse(topQuery.sql().contains("prompt"));
        assertEquals(TASK_ID, topQuery.args()[0]);
        assertEquals(5, topQuery.args()[1]);
        assertTrue(query("GROUP BY model_name").sql().contains("ORDER BY (COALESCE(SUM(input_tokens),0)"));
    }

    @Test
    @DisplayName("top 缺省 → LIMIT 3；top=1/10 合法")
    void defaultAndBoundaryTopValues() {
        stubTaskQuery(List.of(1));
        stubTotalsQuery(totalsRow(10, 2, 1, 0, null, null));
        stubTopCallsQuery(List.of());
        stubByModelQuery(List.of());

        service.taskUsage(TASK_ID, null);
        service.taskUsage(TASK_ID, 1);
        service.taskUsage(TASK_ID, 10);

        List<CapturedQuery> topQueries = queries.stream()
                .filter(q -> q.sql().contains("LIMIT ?"))
                .toList();
        assertEquals(3, topQueries.size());
        assertEquals(3, topQueries.get(0).args()[1]);
        assertEquals(1, topQueries.get(1).args()[1]);
        assertEquals(10, topQueries.get(2).args()[1]);
    }

    @Test
    @DisplayName("缓存全 NULL 保持 null（不写 0）；无调用时 average=null")
    void keepsNullCacheAndAverageWhenNotReported() {
        stubTaskQuery(List.of(500));
        stubTotalsQuery(totalsRow(0, 0, 0, 0, null, null));
        stubTopCallsQuery(List.of());
        stubByModelQuery(List.of());

        TaskUsageData data = service.taskUsage(TASK_ID, 3);

        assertNull(data.cachedInputTokens());
        assertNull(data.cacheCreationInputTokens());
        assertNull(data.averageInputTokens());
    }

    @Test
    @DisplayName("空数据：totals=0、top_calls=[]、by_model=[]、budget=null，不造行")
    void emptyUsageReturnsZerosAndEmptyLists() {
        stubTaskQuery(java.util.Collections.<Integer>singletonList(null));
        stubTotalsQuery(totalsRow(0, 0, 0, 0, null, null));
        stubTopCallsQuery(List.of());
        stubByModelQuery(List.of());

        TaskUsageData data = service.taskUsage(TASK_ID, 3);

        assertNull(data.tokenBudget());
        assertEquals(0, data.inputTokens());
        assertEquals(0, data.outputTokens());
        assertEquals(0, data.llmCalls());
        assertEquals(0, data.estimatedRows());
        assertNull(data.averageInputTokens());
        assertTrue(data.topCalls().isEmpty());
        assertTrue(data.byModel().isEmpty());
    }
}