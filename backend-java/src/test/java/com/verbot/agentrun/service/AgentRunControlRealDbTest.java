package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunStopData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.service.TaskService;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * WB-9 真库验收：{@code agent_run_id ↔ task_runs ↔ tasks} 反查与 owner-only 控制面。
 *
 * <p><b>只读纪律</b>：本文件只执行 {@code SELECT}；stop 路径使用 mock 的
 * {@link TaskService}（真实 stop 的写语义与回归见 {@code TaskServiceImplTest#stop_*}），
 * 用例内以 COUNT 证明任务/运行表行数不变。</p>
 *
 * <p><b>对账对象</b>：G-B2 真后端 E2E 任务 {@code 10714171343}（user 1）的 run
 * {@code 0c832891-f5c9-4a0c-9a2b-ce895426e3ee}（终态 done/ended）：</p>
 * <ol>
 *   <li>detail：run_id 反查 task_id=10714171343，字段与 DB 逐项一致；</li>
 *   <li>stop 反查：调用既有 stop 时传入的 task_id 与 DB 反查一致；</li>
 *   <li>404：跨用户 / 不存在 UUID / 软删任务的 run 统一 40401，不调用 stop；</li>
 *   <li>400：非法 run_id 不查库。</li>
 * </ol>
 *
 * <p>连不上/数据缺失时以 JUnit Assumption 跳过，报告如实记「未实测」，不使用 H2 冒充。</p>
 */
class AgentRunControlRealDbTest {

    private static final long E2E_TASK = 10714171343L;

    private static final String E2E_RUN_ID = "0c832891-f5c9-4a0c-9a2b-ce895426e3ee";

    private static JdbcTemplate jdbc;

    private static AgentRunQueryService queryService;

    private static TaskService taskService;

    private static AgentRunControlService controlService;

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
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM tasks", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM task_runs", Integer.class);

            jdbc = jdbcTemplate;
            queryService = new AgentRunQueryService(jdbcTemplate);
            taskService = Mockito.mock(TaskService.class);
            controlService = new AgentRunControlService(queryService, taskService);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @BeforeEach
    void resetStopMock() {
        if (dbAvailable) {
            Mockito.reset(taskService);
        }
    }

    // ------------------------------------------------------------------
    // V-1：run_id 反查 detail + stop 反查
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库 detail：E2E run 反查 task 10714171343，字段与 DB 一致")
    void realDb_detailByRunId_matchesDb() {
        assumeDb();
        Map<String, Object> run = runRow(E2E_RUN_ID);
        assumeTrue(run != null, "E2E run " + E2E_RUN_ID + " 不存在，未实测");
        long owner = ((Number) run.get("user_id")).longValue();
        long taskId = ((Number) run.get("task_id")).longValue();

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");

        AgentRunItem item = queryService.getAgentRun(owner, E2E_RUN_ID);

        assertEquals(E2E_RUN_ID, item.getAgentRunId());
        assertEquals(E2E_TASK, taskId, "run 必须反查到 E2E 任务 " + E2E_TASK);
        assertEquals(taskId, item.getTaskId());
        assertEquals(run.get("status"), item.getStatus());
        assertEquals(run.get("run_state"), item.getRunState());
        assertEquals(((Number) run.get("attempt_no")).intValue(), item.getAttemptNo());
        assertEquals(toLocalDateTime(run.get("started_at")), item.getStartedAt());
        assertEquals(toLocalDateTime(run.get("ended_at")), item.getEndedAt());
        assertEquals(run.get("ended_reason"), item.getEndedReason());
        assertEquals(run.get("workspace_path"), item.getWorkspacePath());
        assertEquals(run.get("result_summary"), item.getSummary());
        assertEquals(((Number) run.get("agent_id")).longValue(), item.getAgentId());
        assertEquals(run.get("agent_name"), item.getAgentName());
        if (run.get("parent_task_id") == null) {
            assertNull(item.getParentTaskId());
            assertNull(item.getParentAgentId(), "顶层任务 parent_agent_id 必须为 null");
        } else {
            assertEquals(((Number) run.get("parent_task_id")).longValue(), item.getParentTaskId());
            assertEquals(((Number) run.get("parent_agent_id")).longValue(), item.getParentAgentId());
        }

        assertEquals(tasksBefore, count("tasks"));
        assertEquals(runsBefore, count("task_runs"));
        System.out.printf("WB-9 detail: run=%s -> task=%d owner=%d%n",
                E2E_RUN_ID, taskId, owner);
    }

    @Test
    @DisplayName("真库 stop 反查：run_id → task 后调用既有 stop(task_id)，不写任务表")
    void realDb_stopReversesRunToTask() {
        assumeDb();
        Map<String, Object> run = runRow(E2E_RUN_ID);
        assumeTrue(run != null, "E2E run 不存在，未实测");
        long owner = ((Number) run.get("user_id")).longValue();
        long taskId = ((Number) run.get("task_id")).longValue();
        when(taskService.stop(taskId))
                .thenReturn(new TaskStopData(taskId, "cancelled", LocalDateTime.now(), "已下发停止指令"));

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");

        AgentRunStopData data = controlService.stopAgentRun(owner, E2E_RUN_ID);

        assertEquals(E2E_RUN_ID, data.getAgentRunId());
        assertEquals(taskId, data.getTaskId());
        assertEquals("cancelled", data.getStatus());
        verify(taskService).stop(taskId);
        // 控制面自身不写业务表（写事务在既有 stop 内，本用例以 mock 隔离）
        assertEquals(tasksBefore, count("tasks"));
        assertEquals(runsBefore, count("task_runs"));
    }

    // ------------------------------------------------------------------
    // V-1：404 / 400
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库 404：跨用户 / 不存在 UUID / 软删任务 run，均不调用 stop")
    void realDb_ownershipAndSoftDelete_404() {
        assumeDb();
        Map<String, Object> run = runRow(E2E_RUN_ID);
        assumeTrue(run != null, "E2E run 不存在，未实测");
        long owner = ((Number) run.get("user_id")).longValue();

        List<Long> others = jdbc.queryForList(
                "SELECT id FROM users WHERE id <> ? ORDER BY id ASC LIMIT 1", Long.class, owner);
        assumeTrue(!others.isEmpty(), "dev 库无第二个用户，跨用户未实测");
        long other = others.get(0);
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(other, E2E_RUN_ID)).getCode());
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> controlService.stopAgentRun(other, E2E_RUN_ID)).getCode());

        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(owner,
                                "00000000-0000-0000-0000-000000000000")).getCode());

        // 软删任务上的 run：SQL owner + is_deleted 过滤后统一 404
        List<Map<String, Object>> deleted = jdbc.queryForList(
                "SELECT r.run_id, t.user_id FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                        + " WHERE t.is_deleted = 1 ORDER BY r.id ASC LIMIT 1");
        assumeTrue(!deleted.isEmpty(), "dev 库无软删任务 run，软删 404 未实测");
        String deletedRun = String.valueOf(deleted.get(0).get("run_id"));
        long deletedOwner = ((Number) deleted.get(0).get("user_id")).longValue();
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(deletedOwner, deletedRun)).getCode());
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> controlService.stopAgentRun(deletedOwner, deletedRun)).getCode());

        verify(taskService, never()).stop(anyLong());
        System.out.printf("WB-9 404: foreign_user=%d deleted_run=%s%n", other, deletedRun);
    }

    @Test
    @DisplayName("真库 400：非法 run_id 不查库、不调用 stop")
    void realDb_invalidRunId_400() {
        assumeDb();

        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(1L, "not-a-uuid")).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> controlService.stopAgentRun(1L, "not-a-uuid")).getCode());
        verify(taskService, never()).stop(anyLong());
    }

    // ------------------------------------------------------------------
    // 辅助
    // ------------------------------------------------------------------

    /** run + 所属任务（仅 SELECT；顶层/子任务字段一并取回）。 */
    private static Map<String, Object> runRow(String runId) {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT r.run_id, r.task_id, r.state AS run_state, r.attempt_no,"
                        + " r.started_at, r.ended_at, r.ended_reason,"
                        + " t.user_id, t.parent_task_id, t.agent_id, t.status,"
                        + " t.workspace_path, t.result_summary,"
                        + " a.name AS agent_name, p.agent_id AS parent_agent_id"
                        + " FROM task_runs r"
                        + " JOIN tasks t ON t.id = r.task_id"
                        + " LEFT JOIN tasks p ON p.id = t.parent_task_id"
                        + " LEFT JOIN agent_configs a ON a.id = t.agent_id"
                        + " WHERE r.run_id = ?", runId);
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