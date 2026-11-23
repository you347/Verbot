package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunListData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * WB-7 真库只读验收（真实 MySQL dev 库 3307；连不上/数据缺失时以 JUnit Assumption
 * 跳过，报告如实记「未实测」，不使用 H2 冒充）。
 *
 * <p><b>只读纪律</b>：本文件只执行 {@code SELECT}，不插入/更新/删除任何业务数据
 * （无 fixture；用例内用 COUNT 对拍证明任务/运行表行数不变）。</p>
 *
 * <p><b>对账对象</b>：G-B2 真后端 E2E 任务 {@code 10714171343}（user 1）
 * 与其直接子任务 {@code 10714171344/10714171345}：</p>
 * <ol>
 *   <li>V-1/V-2：读模型返回自身 run + 两个子任务 runs，{@code agent_run_id=run_id}，
 *       {@code parent_task_id/parent_agent_id/agent_name} 与 DB 反查一致；</li>
 *   <li>V-4：越权/不存在/软删 404；legacy 无 run 任务返回空数组（不伪造）。</li>
 * </ol>
 *
 * <p>事件归属（V-3）真库对账见 {@code com.verbot.event.service.EventAttributionRealDbTest}
 * （同库、同 E2E 任务，事件 service 的 userId 重载为包内可见，故按包放置）。</p>
 */
class AgentRunQueryServiceRealDbTest {

    private static final long E2E_PARENT = 10714171343L;

    private static final long E2E_CHILD_A = 10714171344L;

    private static final long E2E_CHILD_B = 10714171345L;

    private static JdbcTemplate jdbc;

    private static AgentRunQueryService agentRunService;

    private static volatile boolean dbAvailable;

    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        String host = envOrDefault("MYSQL_HOST", "localhost");
        String port = envOrDefault("MYSQL_PORT", "3307");
        String user = envOrDefault("MYSQL_USERNAME", "root");
        String password = envOrDefault("MYSQL_PASSWORD", "verbot123");
        String url = "jdbc:mysql://" + host + ":" + port + "/verbot"
                + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
        try {
            DriverManagerDataSource dataSource = new DriverManagerDataSource(url, user, password);
            dataSource.setDriverClassName("com.mysql.cj.jdbc.Driver");
            JdbcTemplate jdbcTemplate = new JdbcTemplate(dataSource);
            jdbcTemplate.queryForObject("SELECT 1", Integer.class);
            // 表必须存在：迁移未应用时直接判红，不假绿
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM tasks", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM task_runs", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM agent_configs", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM task_events", Integer.class);

            jdbc = jdbcTemplate;
            agentRunService = new AgentRunQueryService(jdbcTemplate);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    // ------------------------------------------------------------------
    // V-1 / V-2：E2E 任务读模型 + 父子/Agent/run_id 对账
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库 E2E-343：自身 run + 子任务 344/345 runs，父子/agent/run_id 与 DB 一致")
    void realDb_e2eTask_agentRunProjection() {
        assumeDb();
        Map<String, Object> parentTask = taskRow(E2E_PARENT);
        assumeTrue(parentTask != null, "E2E 任务 " + E2E_PARENT + " 不存在，未实测");
        long owner = ((Number) parentTask.get("user_id")).longValue();
        assumeTrue(owner == 1L, "E2E 任务 owner 不是 user 1（实际 " + owner + "），未实测");
        assertEquals(0, ((Number) parentTask.get("is_deleted")).intValue(),
                "E2E 父任务不应是软删行");

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");
        long agentsBefore = count("agent_configs");
        long eventsBefore = count("task_events");

        AgentRunListData data = agentRunService.listAgentRuns(owner, String.valueOf(E2E_PARENT));
        List<AgentRunItem> runs = data.getRuns();

        // 期望集合完全由 DB 反查构建（独立于服务 SQL）
        List<Long> expectedTaskIds = new ArrayList<>();
        expectedTaskIds.add(E2E_PARENT);
        expectedTaskIds.addAll(jdbc.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id = ? AND is_deleted = 0 ORDER BY id ASC",
                Long.class, E2E_PARENT));
        assertTrue(expectedTaskIds.contains(E2E_CHILD_A) && expectedTaskIds.contains(E2E_CHILD_B),
                "E2E 子任务 344/345 必须存在；实际子任务=" + expectedTaskIds);

        List<String> expectedKeys = new ArrayList<>();
        for (Long taskId : expectedTaskIds) {
            for (Map<String, Object> run : jdbc.queryForList(
                    "SELECT run_id, attempt_no FROM task_runs WHERE task_id = ?"
                            + " ORDER BY attempt_no ASC, id ASC", taskId)) {
                expectedKeys.add(taskId + "#" + run.get("run_id")
                        + "#" + run.get("attempt_no"));
            }
        }
        List<String> actualKeys = runs.stream()
                .map(r -> r.getTaskId() + "#" + r.getAgentRunId() + "#" + r.getAttemptNo())
                .toList();
        assertEquals(expectedKeys, actualKeys, "读模型行集合/顺序必须与 DB 反查一致");

        // 三个 E2E run 的逐项关系
        assertE2eRun(runs, E2E_PARENT, null, null);
        assertE2eRun(runs, E2E_CHILD_A, E2E_PARENT, 1L);
        assertE2eRun(runs, E2E_CHILD_B, E2E_PARENT, 1L);

        // 排序：自身在前，子任务按 task_id 升序
        List<Long> orderedTaskIds = runs.stream().map(AgentRunItem::getTaskId)
                .distinct().toList();
        assertEquals(E2E_PARENT, orderedTaskIds.get(0), "自身 run 必须排在最前");
        List<Long> childIds = new ArrayList<>(orderedTaskIds.subList(1, orderedTaskIds.size()));
        List<Long> sortedChildIds = new ArrayList<>(childIds);
        sortedChildIds.sort(Long::compareTo);
        assertEquals(sortedChildIds, childIds, "子任务必须按 task_id 升序");

        // 只读：四张表行数不变
        assertEquals(tasksBefore, count("tasks"));
        assertEquals(runsBefore, count("task_runs"));
        assertEquals(agentsBefore, count("agent_configs"));
        assertEquals(eventsBefore, count("task_events"));

        System.out.printf("WB-7 E2E readmodel: task=%d owner=%d runs=%d order=%s%n",
                E2E_PARENT, owner, runs.size(), actualKeys);
    }

    /** 单个 run 与 DB 反查对账（run_id/attempt/state/时间/agent/status/workspace/summary）。 */
    private static void assertE2eRun(List<AgentRunItem> runs, long taskId,
                                     Long expectedParentTaskId, Long expectedParentAgentId) {
        AgentRunItem item = runs.stream()
                .filter(r -> r.getTaskId() == taskId)
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少 task " + taskId + " 的 run"));
        Map<String, Object> task = taskRow(taskId);
        Map<String, Object> run = jdbc.queryForMap(
                "SELECT run_id, attempt_no, state, started_at, ended_at, ended_reason"
                        + " FROM task_runs WHERE task_id = ? ORDER BY attempt_no ASC, id ASC LIMIT 1",
                taskId);
        Map<String, Object> agent = jdbc.queryForMap(
                "SELECT name FROM agent_configs WHERE id = ?", task.get("agent_id"));

        assertEquals(String.valueOf(run.get("run_id")), item.getAgentRunId(),
                "agent_run_id 必须等于 task_runs.run_id（task " + taskId + "）");
        assertEquals(((Number) run.get("attempt_no")).intValue(), item.getAttemptNo());
        assertEquals(run.get("state"), item.getRunState());
        assertEquals(run.get("ended_reason"), item.getEndedReason());
        assertEquals(toLocalDateTime(run.get("started_at")), item.getStartedAt());
        assertEquals(toLocalDateTime(run.get("ended_at")), item.getEndedAt());

        assertEquals(task.get("status"), item.getStatus());
        assertEquals(((Number) task.get("agent_id")).longValue(), item.getAgentId());
        assertEquals(agent.get("name"), item.getAgentName());
        assertEquals(task.get("workspace_path"), item.getWorkspacePath());
        assertEquals(task.get("result_summary"), item.getSummary());
        assertEquals(expectedParentTaskId, item.getParentTaskId(),
                "parent_task_id 必须由 tasks.parent_task_id 派生（task " + taskId + "）");
        assertEquals(expectedParentAgentId, item.getParentAgentId(),
                "parent_agent_id 必须取父任务 agent（task " + taskId + "）");
    }

    // ------------------------------------------------------------------
    // V-4：归属 404 / legacy 空数组
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库：跨用户/不存在/软删任务统一 40401")
    void realDb_ownership_404() {
        assumeDb();
        Map<String, Object> parentTask = taskRow(E2E_PARENT);
        assumeTrue(parentTask != null, "E2E 任务不存在，未实测");
        long owner = ((Number) parentTask.get("user_id")).longValue();

        List<Long> others = jdbc.queryForList(
                "SELECT id FROM users WHERE id <> ? ORDER BY id ASC LIMIT 1", Long.class, owner);
        assumeTrue(!others.isEmpty(), "dev 库无第二个用户，跨用户未实测");
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> agentRunService.listAgentRuns(others.get(0),
                                String.valueOf(E2E_PARENT))).getCode());

        Long maxId = jdbc.queryForObject("SELECT COALESCE(MAX(id), 0) FROM tasks", Long.class);
        long missing = (maxId == null ? 1L : maxId) + 10_000_000L;
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> agentRunService.listAgentRuns(owner, String.valueOf(missing))).getCode());

        List<Map<String, Object>> deleted = jdbc.queryForList(
                "SELECT id, user_id FROM tasks WHERE is_deleted = 1 ORDER BY id ASC LIMIT 1");
        assumeTrue(!deleted.isEmpty(), "dev 库无软删任务，软删 404 未实测");
        long deletedId = ((Number) deleted.get(0).get("id")).longValue();
        long deletedOwner = ((Number) deleted.get(0).get("user_id")).longValue();
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> agentRunService.listAgentRuns(deletedOwner,
                                String.valueOf(deletedId))).getCode());
    }

    @Test
    @DisplayName("真库 legacy：无 run 的任务返回空数组（不伪造占位）")
    void realDb_legacyTaskWithoutRun_emptyList() {
        assumeDb();
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT t.id, t.user_id FROM tasks t"
                        + " WHERE t.is_deleted = 0"
                        + " AND NOT EXISTS (SELECT 1 FROM task_runs r WHERE r.task_id = t.id)"
                        + " AND NOT EXISTS (SELECT 1 FROM tasks c JOIN task_runs rc"
                        + "   ON rc.task_id = c.id WHERE c.parent_task_id = t.id AND c.is_deleted = 0)"
                        + " ORDER BY t.id ASC LIMIT 1");
        assumeTrue(!rows.isEmpty(), "dev 库无「自身与子任务都无 run」的任务，未实测");
        long taskId = ((Number) rows.get(0).get("id")).longValue();
        long owner = ((Number) rows.get(0).get("user_id")).longValue();

        AgentRunListData data = agentRunService.listAgentRuns(owner, String.valueOf(taskId));

        assertNotNull(data.getRuns());
        assertTrue(data.getRuns().isEmpty(),
                "无 run 的 legacy 任务不得出现伪造 run 行（task " + taskId + "）");
        System.out.printf("WB-7 legacy no-run task=%d -> runs=0%n", taskId);
    }

    // ------------------------------------------------------------------
    // 辅助
    // ------------------------------------------------------------------

    private static Map<String, Object> taskRow(long taskId) {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT id, user_id, agent_id, parent_task_id, status, workspace_path,"
                        + " result_summary, is_deleted FROM tasks WHERE id = ?", taskId);
        return rows.isEmpty() ? null : rows.get(0);
    }

    private static long count(String table) {
        Long value = jdbc.queryForObject("SELECT COUNT(*) FROM " + table, Long.class);
        return value == null ? 0L : value;
    }

    private static LocalDateTime toLocalDateTime(Object raw) {
        if (raw instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        return raw instanceof LocalDateTime localDateTime ? localDateTime : null;
    }

    private static void assumeDb() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}