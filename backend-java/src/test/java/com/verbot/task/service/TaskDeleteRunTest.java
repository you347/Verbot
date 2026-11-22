package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/R9 删除任务收口测试（真实 MySQL dev 库 3307，Backlog B2）。
 *
 * <p>覆盖任务卡验收：删除未终态任务时 {@code is_deleted=1}、状态收敛 {@code cancelled}、
 * active run 收口 {@code ended/cancelled} 并归还并发槽；终态任务删除不改状态、不收口；
 * 重复删除幂等不重复收口。</p>
 *
 * <p>并发槽用「上限 1」的 {@link TaskDispatchLimiter} 直接验证：删除前该用户第二个任务
 * 申请不到槽，删除后可以申请到，证明确实走了 {@code markEnded → release}。</p>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过，报告如实记「未实测」，不使用 H2 冒充。</p>
 */
class TaskDeleteRunTest {

    private static JdbcTemplate jdbc;
    private static TaskWriteTxService writeTx;
    private static TaskDispatchLimiter limiter;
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

            // 槽上限 1：删除前第二个任务申请不到，删除后可以申请到
            TaskDispatchLimiter dispatchLimiter = new TaskDispatchLimiter(jdbcTemplate, 1, 1);
            TaskRunService runService = new TaskRunService(runMapper, jdbcTemplate, dispatchLimiter,
                    new EventStore(jdbcTemplate));
            TaskMandateService mandates = new TaskMandateService(
                    jdbcTemplate, null, null, new ObjectMapper(), new EventStore(jdbcTemplate));

            jdbc = jdbcTemplate;
            limiter = dispatchLimiter;
            writeTx = new TaskWriteTxService(taskMapper, runService, mandates,
                    dispatchLimiter, jdbcTemplate);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：删除 executing 任务 → run 收口 cancelled、槽位归还、任务软删除并收敛")
    void realDb_deleteExecutingTask_endsRunAndReleasesSlot() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        long otherTaskId = taskId + 1;
        String runId = UUID.randomUUID().toString();
        try {
            Owner owner = insertTask(taskId, "executing");
            insertRun(runId, taskId);
            assertTrue(limiter.tryAcquire(taskId, owner.userId()), "首次占槽应成功");
            assertFalse(limiter.tryAcquire(otherTaskId, owner.userId()), "上限 1 已占满，第二个任务应申请不到槽");

            assertTrue(writeTx.deleteTask(taskId, owner.userId()));

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT is_deleted, status, completed_at FROM tasks WHERE id = ?", taskId);
            assertEquals(1, ((Number) task.get("is_deleted")).intValue());
            assertEquals("cancelled", task.get("status"));
            assertNotNull(task.get("completed_at"));

            Map<String, Object> run = jdbc.queryForMap(
                    "SELECT state, ended_reason, ended_at FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", run.get("state"));
            assertEquals("cancelled", run.get("ended_reason"));
            assertNotNull(run.get("ended_at"));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'run_ended'", taskId));

            assertTrue(limiter.tryAcquire(otherTaskId, owner.userId()), "删除后槽位应已归还");
        } finally {
            limiter.release(taskId);
            limiter.release(otherTaskId);
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：删除终态任务 → 只软删除，不改状态、不收口 run")
    void realDb_deleteTerminalTask_keepsStatus() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        try {
            Owner owner = insertTask(taskId, "done");

            assertTrue(writeTx.deleteTask(taskId, owner.userId()));

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT is_deleted, status FROM tasks WHERE id = ?", taskId);
            assertEquals(1, ((Number) task.get("is_deleted")).intValue());
            assertEquals("done", task.get("status"));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'run_ended'", taskId));

            // 重复删除：条件更新 0 行，幂等返回 false
            assertFalse(writeTx.deleteTask(taskId, owner.userId()));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：删除 executing 但无 run 的任务 → 状态收敛 cancelled，不写 run 事件")
    void realDb_deleteExecutingWithoutRun_convergesStatus() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        try {
            Owner owner = insertTask(taskId, "executing");

            assertTrue(writeTx.deleteTask(taskId, owner.userId()));

            assertEquals("cancelled", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", taskId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'run_ended'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 夹具 ----------------------

    private static Owner insertTask(long taskId, String status) {
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过删除收口测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, 'r9-delete-test', 'x', 'text', 'goal', '/tmp', ?)",
                taskId, "r9-" + taskId, userId, agentId, status);
        return new Owner(userId, agentId);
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
        jdbc.update("DELETE FROM task_slots WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static long uniqueTaskId() {
        return 9_600_000_000L + Math.floorMod(System.nanoTime(), 1_000_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}