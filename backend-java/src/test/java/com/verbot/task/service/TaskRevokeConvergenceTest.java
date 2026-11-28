package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.Mockito.mock;

/**
 * P5/R2 撤销收敛测试（真实 MySQL dev 库 3307）。
 *
 * <p>覆盖任务卡验收：</p>
 * <ul>
 *   <li>waiting_input 任务撤销后由看门狗收敛为 {@code error}、active run 收口为 {@code revoked}、
 *       写 {@code revoked_converged} 事件，且 {@code POST /retry} 前已无 active run；</li>
 *   <li>正常（未撤销）的 waiting_input 不被看门狗误收；</li>
 *   <li>executing 但无 run（Python 未运行）撤销后直接收敛；</li>
 *   <li>{@code reissue} 复位撤销三字段并写 {@code mandate_reissued} 事件（撤销后的重试出口）。</li>
 * </ul>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过，报告如实记「未实测」，不使用 H2 冒充。</p>
 */
class TaskRevokeConvergenceTest {

    /** V2-A2：任务工作区使用真实存在的绝对目录。 */
    private static final String TEST_WORKSPACE = System.getProperty("java.io.tmpdir");

    private static final String REVOKED_MESSAGE = TaskMandateService.REVOKED_MESSAGE;

    private static JdbcTemplate jdbc;
    private static TaskMandateService mandateService;
    private static TaskWatchdog watchdog;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    /** 任务所属用户/Agent（复用 dev 库已有行满足外键）。 */
    private record Owner(long userId, long agentId) {
    }

    @BeforeAll
    static void initRealMysql() {
        // 纯手工装配无 Spring 容器，lambda 列名解析依赖 TableInfo
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);

        if (!RealDbTestSupport.isAvailable()) {
            dbUnavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(TaskRunMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            TaskMapper taskMapper = new SqlSessionTemplate(factory).getMapper(TaskMapper.class);
            TaskRunMapper runMapper = new SqlSessionTemplate(factory).getMapper(TaskRunMapper.class);

            TaskDispatchLimiter dispatchLimiter = new TaskDispatchLimiter(jdbcTemplate, 12, 3);
            TaskRunService runService = new TaskRunService(runMapper, jdbcTemplate, dispatchLimiter,
                    new EventStore(jdbcTemplate));
            TaskMandateService mandates = new TaskMandateService(
                    jdbcTemplate, null, null, new ObjectMapper(), new EventStore(jdbcTemplate));
            TaskWriteTxService writeTx = new TaskWriteTxService(
                    taskMapper, runService, mandates, dispatchLimiter, jdbcTemplate);

            // 只走 sweep 的撤销分支：把超时阈值拉到不会命中任何存量任务
            TaskWatchdog taskWatchdog = new TaskWatchdog(
                    jdbcTemplate, mock(NotificationMapper.class), writeTx,
                    mock(PythonInternalClient.class));
            ReflectionTestUtils.setField(taskWatchdog, "enabled", true);
            ReflectionTestUtils.setField(taskWatchdog, "staleMinutes", 100_000);
            ReflectionTestUtils.setField(taskWatchdog, "revokedGraceSeconds", 60);
            // R-10J2：waiting_input TTL 同样拉到不会命中任何存量任务，保持本测试只走撤销分支
            ReflectionTestUtils.setField(taskWatchdog, "waitingInputTtlHours", 100_000);

            jdbc = jdbcTemplate;
            mandateService = mandates;
            watchdog = taskWatchdog;
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：撤销的 waiting_input 被看门狗收敛 error，run 收口 revoked")
    void realDb_revokedWaitingInputConvergedByWatchdog() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            Owner owner = insertTask(taskId, "waiting_input");
            insertMandate(taskId, owner, true);
            insertRun(runId, taskId);

            watchdog.sweep();

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT status, error_message, completed_at FROM tasks WHERE id = ?", taskId);
            assertEquals("error", task.get("status"));
            assertEquals(REVOKED_MESSAGE, task.get("error_message"));
            assertNotNull(task.get("completed_at"));

            Map<String, Object> run = jdbc.queryForMap(
                    "SELECT state, ended_reason, ended_at FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", run.get("state"));
            assertEquals("revoked", run.get("ended_reason"));
            assertNotNull(run.get("ended_at"));
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs"
                    + " WHERE task_id = ? AND state IN ('pending','running')", taskId));

            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'revoked_converged'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：未撤销的正常 waiting_input 不被看门狗误收")
    void realDb_activeWaitingInputNotConverged() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            Owner owner = insertTask(taskId, "waiting_input");
            insertMandate(taskId, owner, false);
            insertRun(runId, taskId);

            watchdog.sweep();

            assertEquals("waiting_input", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId));
            assertEquals("running", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class, runId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'revoked_converged'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：executing 且无 run（Python 未运行）撤销后被收敛，不留 active run")
    void realDb_revokedExecutingWithoutRunConverged() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        try {
            Owner owner = insertTask(taskId, "executing");
            insertMandate(taskId, owner, true);

            watchdog.sweep();

            assertEquals("error", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", taskId));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'revoked_converged'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：reissue 复位撤销三字段并写事件，重复调用不再写")
    void realDb_reissueClearsRevokedFields() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        try {
            Owner owner = insertTask(taskId, "error");
            long mandateId = insertMandate(taskId, owner, true);

            TaskMandateService.Mandate reissued = mandateService.reissue(owner.userId(), taskId);

            assertEquals(mandateId, reissued.id());
            assertTrue(reissued.active(), "重新签发后授权应为有效");
            Map<String, Object> row = jdbc.queryForMap(
                    "SELECT revoked_at, revoked_by, revoke_reason FROM task_mandates WHERE task_id = ?",
                    taskId);
            assertNull(row.get("revoked_at"));
            assertNull(row.get("revoked_by"));
            assertNull(row.get("revoke_reason"));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'mandate_reissued'", taskId));

            // 已有有效授权时幂等：不再写第二个事件
            mandateService.reissue(owner.userId(), taskId);
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'mandate_reissued'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 夹具 ----------------------

    private static Owner insertTask(long taskId, String status) {
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过撤销收敛测");
        long agentId = RealDbTestSupport.BASELINE_AGENT_ID;
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, 'r2-revoke-test', 'x', 'text', 'goal', ?, ?)",
                taskId, "r2-" + taskId, userId, agentId, TEST_WORKSPACE, status);
        return new Owner(userId, agentId);
    }

    /** 插入授权；{@code revoked=true} 时撤销时间取 2 分钟前（超过 60s 宽限）。 */
    private static long insertMandate(long taskId, Owner owner, boolean revoked) {
        jdbc.update(
                "INSERT INTO task_mandates (task_id, user_id, agent_id, strength, origin,"
                        + " scope_json, policy_version, issued_at, revoked_at, revoked_by, revoke_reason)"
                        + " VALUES (?, ?, ?, 'explicit', 'user', '{}', 'pv',"
                        + "         DATE_SUB(NOW(), INTERVAL 10 MINUTE),"
                        + (revoked ? " DATE_SUB(NOW(), INTERVAL 2 MINUTE), ?, '测试撤销')" : " NULL, NULL, NULL)"),
                revoked
                        ? new Object[]{taskId, owner.userId(), owner.agentId(), owner.userId()}
                        : new Object[]{taskId, owner.userId(), owner.agentId()});
        Long id = jdbc.queryForObject(
                "SELECT id FROM task_mandates WHERE task_id = ?", Long.class, taskId);
        assertNotNull(id);
        return id;
    }

    private static void insertRun(String runId, long taskId) {
        jdbc.update(
                "INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                        + " heartbeat_at, created_at, updated_at)"
                        + " VALUES (?, ?, 1, 'running', DATE_SUB(NOW(), INTERVAL 1 MINUTE),"
                        + "         NOW(), NOW(), NOW())",
                runId, taskId);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static void cleanup(long taskId) {
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static long uniqueTaskId() {
        return 9_500_000_000L + Math.floorMod(System.nanoTime(), 1_000_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}