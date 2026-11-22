package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.callback.mapper.CallbackDedupMapper;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.LlmUsageMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.callback.entity.CallbackDedup;
import com.verbot.task.service.TaskDispatchLimiter;
import com.verbot.task.service.TaskRunService;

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
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/B3 回调乱序与 run 缺失守卫（真实 MySQL dev 库 3307）。
 *
 * <p>覆盖任务卡验收：done 后收到 executing / cancelled 后收到 done 不改库；已软删除任务
 * 回调不复活；合法 executing→done 仍生效；被拒回调只写 {@code task_events(report_rejected)}，
 * 且不消耗 {@code request_id}；旧协议（无 run_id）反向迁移被白名单拦截。</p>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过，报告如实记「未实测」，不使用 H2 冒充。</p>
 */
class CallbackStatusGuardTest {

    private static JdbcTemplate jdbc;
    private static TaskDispatchLimiter limiter;
    private static CallbackServiceImpl service;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
        TableInfoHelper.initTableInfo(assistant, CallbackDedup.class);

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
            configuration.addMapper(TaskStepMapper.class);
            configuration.addMapper(CallbackDedupMapper.class);
            configuration.addMapper(com.verbot.agent.mapper.AgentMapper.class);
            configuration.addMapper(ConversationLogMapper.class);
            configuration.addMapper(OutputMapper.class);
            configuration.addMapper(NotificationMapper.class);
            configuration.addMapper(GlobalMemoryMapper.class);
            configuration.addMapper(AgentMessageMapper.class);
            configuration.addMapper(WorkReportMapper.class);
            configuration.addMapper(LlmUsageMapper.class);
            configuration.addMapper(SessionMapper.class);
            // P6/A1 起 CallbackServiceImpl 构造器多带一个账本 mapper：不注册就取不到，
            // 整个 init 会落进 catch，7 条用例会以「MySQL 不可用」为由集体跳过（假绿）。
            configuration.addMapper(com.verbot.callback.mapper.ToolResultEventMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);

            TaskDispatchLimiter dispatchLimiter = new TaskDispatchLimiter(jdbcTemplate, 12, 3);
            TaskRunService runService = new TaskRunService(
                    template.getMapper(TaskRunMapper.class), jdbcTemplate, dispatchLimiter,
                    new com.verbot.event.service.EventStore(jdbcTemplate));
            CallbackDedupStore dedupStore = new CallbackDedupStore(
                    template.getMapper(CallbackDedupMapper.class));
            // 状态回调不触达快照落盘；其余依赖全部用真实 mapper
            service = new CallbackServiceImpl(
                    template.getMapper(TaskMapper.class),
                    template.getMapper(com.verbot.agent.mapper.AgentMapper.class),
                    template.getMapper(TaskStepMapper.class),
                    template.getMapper(ConversationLogMapper.class),
                    template.getMapper(OutputMapper.class),
                    template.getMapper(NotificationMapper.class),
                    template.getMapper(GlobalMemoryMapper.class),
                    template.getMapper(AgentMessageMapper.class),
                    template.getMapper(WorkReportMapper.class),
                    template.getMapper(LlmUsageMapper.class),
                    template.getMapper(SessionMapper.class),
                    new ObjectMapper(),
                    jdbcTemplate,
                    null,
                    dedupStore,
                    runService,
                    template.getMapper(com.verbot.callback.mapper.ToolResultEventMapper.class),
                    new com.verbot.event.service.EventStore(jdbcTemplate));

            jdbc = jdbcTemplate;
            limiter = dispatchLimiter;
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：done 后收到 executing → tasks/steps/run 全不改，只写 report_rejected")
    void realDb_doneThenExecuting_keepsDone() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "done", 0, "原结果");
            jdbc.update("UPDATE tasks SET completed_at = DATE_SUB(NOW(), INTERVAL 1 HOUR) WHERE id = ?", taskId);
            Object completedBefore = jdbc.queryForObject(
                    "SELECT completed_at FROM tasks WHERE id = ?", Object.class, taskId);
            insertStep(taskId, "executing");
            insertRun(runId, taskId, "ended");

            service.callbackTaskStatus(taskId, statusRequest("executing", runId, requestId));

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT status, result_summary, is_deleted, completed_at FROM tasks WHERE id = ?", taskId);
            assertEquals("done", task.get("status"));
            assertEquals("原结果", task.get("result_summary"));
            assertEquals(0, ((Number) task.get("is_deleted")).intValue());
            assertEquals(String.valueOf(completedBefore), String.valueOf(task.get("completed_at")));
            assertEquals("executing", jdbc.queryForObject(
                    "SELECT status FROM task_steps WHERE task_id = ? AND step_order = 1", String.class, taskId));
            assertEquals("ended", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class, runId));
            assertEquals(0, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'report_rejected'", taskId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'run_ended'", taskId));
            assertTrue(rejectedPayload(taskId).contains("terminal_state"));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：cancelled 后收到 done → 终态不被覆盖")
    void realDb_cancelledThenDone_keepsCancelled() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "cancelled", 0, null);
            jdbc.update("UPDATE tasks SET completed_at = DATE_SUB(NOW(), INTERVAL 1 HOUR) WHERE id = ?", taskId);
            Object completedBefore = jdbc.queryForObject(
                    "SELECT completed_at FROM tasks WHERE id = ?", Object.class, taskId);

            CallbackTaskStatusRequest request = statusRequest("done", null, requestId);
            request.setResultSummary("迟到的完成");
            service.callbackTaskStatus(taskId, request);

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT status, result_summary, completed_at FROM tasks WHERE id = ?", taskId);
            assertEquals("cancelled", task.get("status"));
            assertNull(task.get("result_summary"));
            assertEquals(String.valueOf(completedBefore), String.valueOf(task.get("completed_at")));
            assertEquals(0, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertTrue(rejectedPayload(taskId).contains("terminal_state"));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：已软删除任务收到回调 → is_deleted=1 且状态不复活")
    void realDb_softDeletedTask_notRevived() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "cancelled", 1, null);

            service.callbackTaskStatus(taskId, statusRequest("executing", null, requestId));

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT status, is_deleted FROM tasks WHERE id = ?", taskId);
            assertEquals(1, ((Number) task.get("is_deleted")).intValue());
            assertEquals("cancelled", task.get("status"));
            assertEquals(0, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'report_rejected'", taskId));
            assertTrue(rejectedPayload(taskId).contains("task_deleted"));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：合法 executing→done（active run）→ 任务/run/步骤全部收口")
    void realDb_executingToDone_applies() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "executing", 0, null);
            insertRun(runId, taskId, "running");
            insertStep(taskId, "executing");

            CallbackTaskStatusRequest request = statusRequest("done", runId, requestId);
            request.setResultSummary("完成");
            service.callbackTaskStatus(taskId, request);

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT status, result_summary, completed_at FROM tasks WHERE id = ?", taskId);
            assertEquals("done", task.get("status"));
            assertEquals("完成", task.get("result_summary"));
            assertNotNull(task.get("completed_at"));

            Map<String, Object> run = jdbc.queryForMap(
                    "SELECT state, ended_reason, report_status FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", run.get("state"));
            assertEquals("completed", run.get("ended_reason"));
            assertEquals("done", run.get("report_status"));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'run_ended'", taskId));

            assertEquals("done", jdbc.queryForObject(
                    "SELECT status FROM task_steps WHERE task_id = ? AND step_order = 1", String.class, taskId));
            assertEquals(1, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'report_rejected'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：被拒回调不消耗 request_id → run 就绪后同键重试可生效")
    void realDb_rejectedCallback_doesNotConsumeRequestId() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "planning", 0, null);
            CallbackTaskStatusRequest request = statusRequest("executing", runId, requestId);

            // run 尚未登记：本次被拒，且不得占用 request_id
            service.callbackTaskStatus(taskId, request);
            assertEquals("planning", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId));
            assertEquals(0, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'report_rejected'", taskId));
            assertTrue(rejectedPayload(taskId).contains("run_not_found"));

            // run 就绪（pending 即 active）后同 request_id 重试：必须真正生效
            insertRun(runId, taskId, "pending");
            service.callbackTaskStatus(taskId, request);

            assertEquals("executing", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId));
            assertEquals("running", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class, runId));
            assertEquals(1, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'report_rejected'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：旧协议（无 run_id）executing→planning 反向迁移被拒")
    void realDb_legacyRegression_rejected() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "executing", 0, null);

            service.callbackTaskStatus(taskId, statusRequest("planning", null, requestId));

            assertEquals("executing", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId));
            assertEquals(0, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertTrue(rejectedPayload(taskId).contains("illegal_transition"));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：旧协议（无 run_id）executing→done 白名单放行")
    void realDb_legacyExecutingToDone_applies() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String requestId = uuidRequestId();
        try {
            insertTask(taskId, "executing", 0, null);

            service.callbackTaskStatus(taskId, statusRequest("done", null, requestId));

            Map<String, Object> task = jdbc.queryForMap(
                    "SELECT status, completed_at FROM tasks WHERE id = ?", taskId);
            assertEquals("done", task.get("status"));
            assertNotNull(task.get("completed_at"));
            assertEquals(1, count("SELECT COUNT(*) FROM callback_dedup WHERE op = 'task_status' AND request_id = ?",
                    requestId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'report_rejected'", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 夹具 ----------------------

    private static CallbackTaskStatusRequest statusRequest(String status, String runId, String requestId) {
        CallbackTaskStatusRequest request = new CallbackTaskStatusRequest();
        request.setStatus(status);
        request.setRunId(runId);
        request.setRequestId(requestId);
        return request;
    }

    private static void insertTask(long taskId, String status, int isDeleted, String resultSummary) {
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过 B3 状态守卫测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, is_deleted, result_summary)"
                        + " VALUES (?, ?, ?, ?, 'b3-status-guard', 'x', 'text', 'goal', '/tmp', ?, ?, ?)",
                taskId, "b3-" + taskId, userId, agentId, status, isDeleted, resultSummary);
    }

    private static void insertRun(String runId, long taskId, String state) {
        boolean ended = "ended".equals(state);
        jdbc.update(
                "INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                        + " ended_at, ended_reason, report_status, created_at, updated_at)"
                        + " VALUES (?, ?, 1, ?, DATE_SUB(NOW(), INTERVAL 2 MINUTE),"
                        + "         ?, ?, ?, NOW(), NOW())",
                runId, taskId, state,
                ended ? new java.sql.Timestamp(System.currentTimeMillis()) : null,
                ended ? "completed" : null,
                ended ? "done" : null);
    }

    private static void insertStep(long taskId, String status) {
        jdbc.update(
                "INSERT INTO task_steps (task_id, step_order, description, step_type, status)"
                        + " VALUES (?, 1, '占位步骤', 'action', ?)",
                taskId, status);
    }

    private static String rejectedPayload(long taskId) {
        return jdbc.queryForObject(
                "SELECT payload FROM task_events WHERE task_id = ? AND event_type = 'report_rejected'"
                        + " ORDER BY id DESC LIMIT 1",
                String.class, taskId);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static void cleanup(long taskId) {
        jdbc.update("DELETE FROM callback_dedup WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_steps WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        if (limiter != null) {
            limiter.release(taskId);
        }
    }

    private static long uniqueTaskId() {
        return 9_700_000_000L + Math.floorMod(System.nanoTime(), 1_000_000_000L);
    }

    private static String uuidRequestId() {
        return "b3" + UUID.randomUUID().toString().substring(2);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}