package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunListData;
import com.verbot.common.exception.BusinessException;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.fasterxml.jackson.annotation.JsonInclude;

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

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link AgentRunQueryService} 单元测试（WB-7 · D1/D5）。
 *
 * <p>纯 Mockito，不连数据库：验证 SQL 形状（join tasks/task_runs/agent_configs、
 * 只含有 run_id 的行、自身前/子任务 task_id 升序的稳定排序）、父子/Agent 字段映射、
 * 顶层 parent 为 null、legacy 无 run 不返回、越权/不存在/软删 404、空子任务只返回
 * 自身 run、非法 task_id 400、未登录 401 与 JSON 形状（显式 null、snake_case）。
 * 真库/真实 E2E 数据见 {@code AgentRunQueryServiceRealDbTest}。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentRunQueryServiceTest {

    private static final long TASK_ID = 10714171343L;

    /** WB-9 真库 E2E run（task 10714171343）。 */
    private static final String RUN_ID = "0c832891-f5c9-4a0c-9a2b-ce895426e3ee";

    @Mock
    private JdbcTemplate jdbcTemplate;

    private final List<CapturedQuery> queries = new ArrayList<>();

    private final Deque<List<Map<String, Object>>> runPages = new ArrayDeque<>();

    private AgentRunQueryService service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeEach
    void setUp() {
        service = new AgentRunQueryService(jdbcTemplate);
        queries.clear();
        runPages.clear();
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private record CapturedQuery(String sql, Object[] args) {
    }

    @SafeVarargs
    private final void stub(List<Map<String, Object>> ownerRows, List<Map<String, Object>>... pages) {
        runPages.addAll(Arrays.asList(pages));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            Object[] raw = invocation.getArguments();
            Object[] args = raw.length == 2 && raw[1] instanceof Object[] array
                    ? array
                    : Arrays.copyOfRange(raw, 1, raw.length);
            queries.add(new CapturedQuery(sql, args));
            if (sql.startsWith("SELECT user_id, is_deleted FROM tasks")) {
                return ownerRows;
            }
            return runPages.isEmpty() ? List.of() : runPages.poll();
        });
    }

    private CapturedQuery query(String sqlFragment) {
        return queries.stream()
                .filter(q -> q.sql().contains(sqlFragment))
                .findFirst()
                .orElseThrow(() -> new AssertionError("未执行包含 " + sqlFragment + " 的查询"));
    }

    private List<CapturedQuery> runQueries() {
        return queries.stream()
                .filter(q -> !q.sql().startsWith("SELECT user_id, is_deleted FROM tasks"))
                .toList();
    }

    private static Map<String, Object> ownerRow(long userId, int deleted) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("user_id", userId);
        row.put("is_deleted", deleted);
        return row;
    }

    /** 与 SELECT_RUNS 列别名一一对应的投影行。 */
    private static Map<String, Object> runRow(long taskId, Long parentTaskId, Long parentAgentId,
                                              String runId, int attemptNo) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("task_id", taskId);
        row.put("parent_task_id", parentTaskId);
        row.put("parent_agent_id", parentAgentId);
        row.put("agent_id", 1L);
        row.put("agent_name", "百炼助手");
        row.put("status", "done");
        row.put("workspace_path", "C:/Users/Lenovo/Desktop/Verbot/demo-workspace");
        row.put("summary", "任务摘要");
        row.put("run_id", runId);
        row.put("run_state", "ended");
        row.put("attempt_no", attemptNo);
        row.put("started_at", Timestamp.valueOf(LocalDateTime.of(2026, 11, 23, 18, 27, 6)));
        row.put("ended_at", Timestamp.valueOf(LocalDateTime.of(2026, 11, 23, 18, 27, 9)));
        row.put("ended_reason", "completed");
        return row;
    }

    // ------------------------------------------------------------------
    // 查询形状 / 排序
    // ------------------------------------------------------------------

    @Test
    @DisplayName("查询形状：join tasks/task_runs/agent_configs，只含有 run_id 的行，稳定排序")
    void queryShape_joinsAndStableOrdering() {
        stub(List.of(ownerRow(7L, 0)),
                List.of(runRow(TASK_ID, null, null, "run-self", 1),
                        runRow(10714171344L, TASK_ID, 1L, "run-c1", 1),
                        runRow(10714171345L, TASK_ID, 1L, "run-c2", 1)));

        AgentRunListData data = service.listAgentRuns(String.valueOf(TASK_ID));

        assertEquals(3, data.getRuns().size());
        assertArrayEquals(new Object[]{TASK_ID}, query("SELECT user_id").args());
        CapturedQuery runs = query("FROM tasks t");
        assertTrue(runs.sql().contains("JOIN task_runs r ON r.task_id = t.id"), runs.sql());
        assertTrue(runs.sql().contains("LEFT JOIN tasks p ON p.id = t.parent_task_id"), runs.sql());
        assertTrue(runs.sql().contains("LEFT JOIN agent_configs a ON a.id = t.agent_id"),
                runs.sql());
        assertTrue(runs.sql().contains("WHERE (t.id = ? OR t.parent_task_id = ?)"), runs.sql());
        assertTrue(runs.sql().contains("AND t.user_id = ?"), runs.sql());
        assertTrue(runs.sql().contains("t.is_deleted = 0"), runs.sql());
        assertTrue(runs.sql().contains("r.run_id IS NOT NULL"), runs.sql());
        assertTrue(runs.sql().contains("ORDER BY CASE WHEN t.id = ? THEN 0 ELSE 1 END"),
                runs.sql());
        assertTrue(runs.sql().contains("t.id ASC, r.attempt_no ASC, r.id ASC"), runs.sql());
        assertArrayEquals(new Object[]{TASK_ID, TASK_ID, 7L, TASK_ID}, runs.args());
    }

    @Test
    @DisplayName("排序稳定：多 attempt 按 attempt_no/id 升序、行序原样映射")
    void ordering_attemptsAscending() {
        stub(List.of(ownerRow(7L, 0)),
                List.of(runRow(TASK_ID, null, null, "run-a1", 1),
                        runRow(TASK_ID, null, null, "run-a2", 2)));

        List<AgentRunItem> runs = service.listAgentRuns(String.valueOf(TASK_ID)).getRuns();

        assertEquals(List.of("run-a1", "run-a2"),
                runs.stream().map(AgentRunItem::getAgentRunId).toList());
        assertEquals(List.of(1, 2), runs.stream().map(AgentRunItem::getAttemptNo).toList());
    }

    // ------------------------------------------------------------------
    // 字段映射：父子 / Agent / 运行态
    // ------------------------------------------------------------------

    @Test
    @DisplayName("顶层任务 run：agent_run_id=run_id，parent_task_id/parent_agent_id 为 null")
    void rootRun_parentFieldsNull() {
        stub(List.of(ownerRow(7L, 0)),
                List.of(runRow(TASK_ID, null, null, "0c832891-f5c9-4a0c-9a2b-ce895426e3ee", 1)));

        AgentRunItem item = service.listAgentRuns(String.valueOf(TASK_ID)).getRuns().get(0);

        assertEquals("0c832891-f5c9-4a0c-9a2b-ce895426e3ee", item.getAgentRunId());
        assertEquals(TASK_ID, item.getTaskId());
        assertNull(item.getParentTaskId());
        assertNull(item.getParentAgentId());
        assertEquals(1L, item.getAgentId());
        assertEquals("百炼助手", item.getAgentName());
        assertEquals("done", item.getStatus());
        assertEquals("ended", item.getRunState());
        assertEquals(1, item.getAttemptNo());
        assertEquals(LocalDateTime.of(2026, 11, 23, 18, 27, 6), item.getStartedAt());
        assertEquals(LocalDateTime.of(2026, 11, 23, 18, 27, 9), item.getEndedAt());
        assertEquals("completed", item.getEndedReason());
        assertEquals("C:/Users/Lenovo/Desktop/Verbot/demo-workspace", item.getWorkspacePath());
        assertEquals("任务摘要", item.getSummary());
    }

    @Test
    @DisplayName("子任务 run：parent_task_id 与 parent_agent_id 由父任务派生")
    void childRun_derivesParentTaskAndAgent() {
        stub(List.of(ownerRow(7L, 0)),
                List.of(runRow(10714171344L, TASK_ID, 1L, "run-child", 1)));

        AgentRunItem item = service.listAgentRuns(String.valueOf(TASK_ID)).getRuns().get(0);

        assertEquals(10714171344L, item.getTaskId());
        assertEquals(TASK_ID, item.getParentTaskId());
        assertEquals(1L, item.getParentAgentId());
        assertEquals(1L, item.getAgentId());
        assertEquals("run-child", item.getAgentRunId());
    }

    @Test
    @DisplayName("空子任务：只返回自身 run")
    void emptyChildren_onlySelfRun() {
        stub(List.of(ownerRow(7L, 0)),
                List.of(runRow(TASK_ID, null, null, "run-self", 1)));

        AgentRunListData data = service.listAgentRuns(String.valueOf(TASK_ID));

        assertEquals(1, data.getRuns().size());
        assertEquals(TASK_ID, data.getRuns().get(0).getTaskId());
        assertNull(data.getRuns().get(0).getParentTaskId());
    }

    @Test
    @DisplayName("legacy：任务/子任务无 run 行 → 空数组（SQL 排除，不伪造占位）")
    void legacyWithoutRun_returnsEmpty() {
        stub(List.of(ownerRow(7L, 0)), List.of());

        AgentRunListData data = service.listAgentRuns(String.valueOf(TASK_ID));

        assertTrue(data.getRuns().isEmpty());
        assertTrue(query("FROM tasks t").sql().contains("r.run_id IS NOT NULL"));
    }

    // ------------------------------------------------------------------
    // 归属 / 参数 / 登录
    // ------------------------------------------------------------------

    @Test
    @DisplayName("归属：不存在/非本人/已软删统一 40401，且不执行 run 查询")
    void ownership_missingForeignAndDeleted_404() {
        stub(List.of());
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listAgentRuns(String.valueOf(TASK_ID))).getCode());

        queries.clear();
        stub(List.of(ownerRow(8L, 0)));
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listAgentRuns(String.valueOf(TASK_ID))).getCode());

        queries.clear();
        stub(List.of(ownerRow(7L, 1)));
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listAgentRuns(String.valueOf(TASK_ID))).getCode());

        assertTrue(runQueries().isEmpty(), "归属失败后不得查 run 行");
    }

    @Test
    @DisplayName("task_id：非数字/非正数/空 → 40001，且不查库")
    void invalidTaskId_400() {
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listAgentRuns("abc")).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listAgentRuns("-1")).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listAgentRuns(" ")).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    // ------------------------------------------------------------------
    // WB-9：单 run 详情（run_id 反查）
    // ------------------------------------------------------------------

    @Test
    @DisplayName("WB-9 detail：run_id 反查 task_runs→tasks，owner 过滤，复用 AgentRunItem 映射")
    void detailByRunId_mapsOwnedRun() {
        stub(List.of(), List.of(runRow(TASK_ID, null, null, RUN_ID, 1)));

        AgentRunItem item = service.getAgentRun(RUN_ID);

        assertEquals(RUN_ID, item.getAgentRunId());
        assertEquals(TASK_ID, item.getTaskId());
        assertNull(item.getParentTaskId());
        assertNull(item.getParentAgentId());
        assertEquals(1L, item.getAgentId());
        assertEquals("百炼助手", item.getAgentName());
        assertEquals("done", item.getStatus());
        assertEquals("ended", item.getRunState());
        assertEquals(1, item.getAttemptNo());
        assertEquals("completed", item.getEndedReason());

        CapturedQuery detail = query("FROM task_runs r");
        assertTrue(detail.sql().contains("JOIN tasks t ON t.id = r.task_id"), detail.sql());
        assertTrue(detail.sql().contains("LEFT JOIN tasks p ON p.id = t.parent_task_id"),
                detail.sql());
        assertTrue(detail.sql().contains("LEFT JOIN agent_configs a ON a.id = t.agent_id"),
                detail.sql());
        assertTrue(detail.sql().contains("WHERE r.run_id = ? AND t.user_id = ?"
                + " AND t.is_deleted = 0"), detail.sql());
        assertTrue(detail.sql().contains("LIMIT 1"), detail.sql());
        assertArrayEquals(new Object[]{RUN_ID, 7L}, detail.args());
    }

    @Test
    @DisplayName("WB-9 detail：run 不存在/越权/软删 → SQL 空行统一 40401（不枚举）")
    void detailByRunId_missingOrForeign_404() {
        stub(List.of(), List.of());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.getAgentRun(RUN_ID));

        assertEquals(40401, ex.getCode());
        assertTrue(query("FROM task_runs r").sql().contains("t.user_id = ?"));
    }

    @Test
    @DisplayName("WB-9 detail：run_id 非 UUID/空/超长 → 40001，且不查库")
    void detailByRunId_invalidFormat_400() {
        String tooLong = RUN_ID + "x";
        String noHyphen = "0c832891f5c94a0c9a2bce895426e3ee";
        for (String bad : new String[]{"abc", "", " ", tooLong, noHyphen, "../" + RUN_ID}) {
            assertEquals(40001, assertThrows(BusinessException.class,
                    () -> service.getAgentRun(bad)).getCode(), "run_id=" + bad);
        }
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("WB-9 detail：未登录 → 40101，且不查库")
    void detailByRunId_notLoggedIn_401() {
        stpUtilMock.when(StpUtil::getLoginIdAsLong)
                .thenThrow(new NotLoginException(NotLoginException.NOT_TOKEN, null, "login"));

        assertEquals(40101, assertThrows(BusinessException.class,
                () -> service.getAgentRun(RUN_ID)).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("未登录：NotLoginException → 40101，且不查库")
    void notLoggedIn_401() {
        stpUtilMock.when(StpUtil::getLoginIdAsLong)
                .thenThrow(new NotLoginException(NotLoginException.NOT_TOKEN, null, "login"));

        assertEquals(40101, assertThrows(BusinessException.class,
                () -> service.listAgentRuns(String.valueOf(TASK_ID))).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    // ------------------------------------------------------------------
    // JSON 形状
    // ------------------------------------------------------------------

    @Test
    @DisplayName("JSON 形状：字段按卡面顺序 snake_case；顶层 parent 显式 null")
    void jsonShape_snakeCaseAndExplicitNulls() {
        JsonMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
                .build();

        stub(List.of(ownerRow(7L, 0)),
                List.of(runRow(TASK_ID, null, null, "run-1", 1)));
        AgentRunListData data = service.listAgentRuns(String.valueOf(TASK_ID));

        JsonNode json = mapper.readTree(mapper.writeValueAsString(data)).get("runs").get(0);

        assertEquals(List.of("agent_run_id", "task_id", "parent_task_id", "parent_agent_id",
                        "agent_id", "agent_name", "status", "run_state", "attempt_no",
                        "started_at", "ended_at", "ended_reason", "workspace_path", "summary"),
                List.copyOf(json.propertyNames()));
        assertTrue(json.get("parent_task_id").isNull(), "顶层 parent_task_id 必须显式 null");
        assertTrue(json.get("parent_agent_id").isNull(), "顶层 parent_agent_id 必须显式 null");
        assertEquals("run-1", json.get("agent_run_id").asText());
    }
}