package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskRunMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import javax.sql.DataSource;
import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * P5/V2 {@link TaskRunService} 测试。
 *
 * <p>覆盖两层：</p>
 * <ul>
 *   <li>Mockito 单测：startRun 的 active-run 拒绝、attempt_no 递增、markRunning/markEnded、
 *       heartbeat、sweepStaleRuns；</li>
 *   <li>真实 MySQL（dev 库 3307）集成测：「同一任务重复 startRun 只 1 个 active」、
 *       「插一条 heartbeat_at=NOW()-2min 的 running run 后 sweep → ended_reason=restarted
 *       且 task_events 有 run_ended 行」。使用唯一 task/run id，finally 清理。</li>
 * </ul>
 *
 * <p>集成测连不上 MySQL 时以 JUnit Assumption 跳过（报告如实写「未实测」），
 * 不使用 H2/SQLite 冒充。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskRunServiceTest {

    @Mock
    private TaskRunMapper taskRunMapper;

    @Mock
    private JdbcTemplate jdbcTemplate;

    /** 并发槽（P5/V5）：run 终态必须释放。 */
    @Mock
    private TaskDispatchLimiter taskDispatchLimiter;

    @InjectMocks
    private TaskRunService service;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
    }

    private static Task task(long id) {
        Task task = new Task();
        task.setId(id);
        return task;
    }

    private static TaskRun run(String runId, long taskId, String state) {
        TaskRun run = new TaskRun();
        run.setRunId(runId);
        run.setTaskId(taskId);
        run.setState(state);
        return run;
    }

    // ---------------------- Mockito 单测 ----------------------

    @Test
    @DisplayName("startRun：已有 active run → 业务异常，且不插入新 run")
    void startRun_rejectsActiveRun() {
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class), any())).thenReturn(List.of(42L));
        when(taskRunMapper.selectOne(any())).thenReturn(run("active-run", 42L, "running"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.startRun(task(42L)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskRunMapper, never()).insert(any(TaskRun.class));
    }

    @Test
    @DisplayName("startRun：attempt_no = MAX+1，state=pending，run_id 为 36 字符 UUID，写 dispatched 事件")
    void startRun_incrementsAttemptNo() {
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class), any())).thenReturn(List.of(42L));
        when(taskRunMapper.selectOne(any())).thenReturn(null);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L))).thenReturn(2L);

        TaskRun created = service.startRun(task(42L));

        assertEquals(3, created.getAttemptNo());
        assertEquals("pending", created.getState());
        assertEquals(42L, created.getTaskId());
        assertNotNull(created.getRunId());
        assertEquals(36, created.getRunId().length());

        ArgumentCaptor<TaskRun> captor = ArgumentCaptor.forClass(TaskRun.class);
        verify(taskRunMapper).insert(captor.capture());
        assertEquals(created.getRunId(), captor.getValue().getRunId());

        verify(jdbcTemplate).update(anyString(),
                eq(42L), eq(created.getRunId()), eq("dispatched"), anyString(), eq("system"));
    }

    @Test
    @DisplayName("markRunning：pending → running，补 started_at，并写 run_started 事件")
    void markRunning_updatesStateAndWritesEvent() {
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-1", 42L, "pending"));
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 1, 0);
        when(jdbcTemplate.update(anyString(), eq(at), eq("r-1"))).thenReturn(1);

        service.markRunning("r-1", at);

        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("UPDATE task_runs SET state = 'running'")),
                eq(at), eq("r-1"));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_events")),
                eq(42L), eq("r-1"), eq("run_started"), anyString(), eq("python"));
    }

    @Test
    @DisplayName("markEnded：置 ended + ended_reason + report_*，并写 run_ended 事件")
    void markEnded_closesRunAndWritesEvent() {
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-2", 42L, "running"));
        when(jdbcTemplate.update(anyString(), eq("error"), eq("error"), eq("boom"), eq("r-2")))
                .thenReturn(1);

        service.markEnded("r-2", "error", "error", "boom");

        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("UPDATE task_runs SET state = 'ended'")),
                eq("error"), eq("error"), eq("boom"), eq("r-2"));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_events")),
                eq(42L), eq("r-2"), eq("run_ended"), anyString(), eq("python"));
        verify(taskDispatchLimiter).release(42L);
    }

    @Test
    @DisplayName("markEnded：run 已是终态（rows=0）→ 不重复释放并发槽")
    void markEnded_alreadyEnded_doesNotReleaseTwice() {
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-2", 42L, "ended"));
        when(jdbcTemplate.update(anyString(), eq("error"), eq("error"), eq("boom"), eq("r-2")))
                .thenReturn(0);

        service.markEnded("r-2", "error", "error", "boom");

        verify(taskDispatchLimiter, never()).release(anyLong());
    }

    @Test
    @DisplayName("heartbeat：pending run 第一次心跳 → 置 running 并写 1 条 run_started")
    void heartbeat_pendingRun_writesRunStarted() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 2, 0);
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-3", 42L, "pending"));
        when(jdbcTemplate.update(anyString(), eq(at), eq(at), eq("host-a"), eq("r-3"), eq(42L)))
                .thenReturn(1);
        when(jdbcTemplate.update(anyString(), eq(42L), eq("r-3"), eq("run_started"),
                anyString(), eq("python"))).thenReturn(1);

        assertTrue(service.heartbeat(42L, "r-3", at, "host-a"));

        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("heartbeat_at") && sql.contains("state = CASE")),
                eq(at), eq(at), eq("host-a"), eq("r-3"), eq(42L));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_events")),
                eq(42L), eq("r-3"), eq("run_started"), anyString(), eq("python"));
    }

    @Test
    @DisplayName("heartbeat：run 已是 running → 不重复写 run_started")
    void heartbeat_alreadyRunning_doesNotRewriteRunStarted() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 2, 30);
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-3", 42L, "running"));
        when(jdbcTemplate.update(anyString(), eq(at), eq(at), eq("host-a"), eq("r-3"), eq(42L)))
                .thenReturn(1);

        assertTrue(service.heartbeat(42L, "r-3", at, "host-a"));

        verify(jdbcTemplate, never()).update(anyString(),
                eq(42L), eq("r-3"), eq("run_started"), anyString(), eq("python"));
    }

    @Test
    @DisplayName("heartbeat：run 不存在 → false（调用方据此返回 404）")
    void heartbeat_missingRun_returnsFalse() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 3, 0);
        when(jdbcTemplate.update(anyString(), eq(at), eq(at), org.mockito.ArgumentMatchers.isNull(),
                eq("r-x"), eq(42L))).thenReturn(0);
        when(jdbcTemplate.queryForObject(anyString(), eq(Integer.class), eq("r-x"), eq(42L))).thenReturn(0);

        assertFalse(service.heartbeat(42L, "r-x", at, null));
    }

    @Test
    @DisplayName("sweepStaleRuns：running 且心跳过期 → ended/restarted，payload 带 from_state=running")
    void sweepStaleRuns_closesStaleRun() {
        Map<String, Object> row = new HashMap<>();
        row.put("run_id", "r-4");
        row.put("task_id", 42L);
        row.put("state", "running");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-4"), eq("running"))).thenReturn(1);

        int swept = service.sweepStaleRuns(90);

        assertEquals(1, swept);
        verify(jdbcTemplate).queryForList(
                argThat(sql -> sql.contains("COALESCE(heartbeat_at, started_at, created_at)")),
                any(Object[].class));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("ended_reason")),
                eq("restarted"), eq("r-4"), eq("running"));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_events")),
                eq(42L), eq("r-4"), eq("run_ended"),
                eq("{\"ended_reason\":\"restarted\",\"from_state\":\"running\"}"), eq("system"));
        verify(taskDispatchLimiter).release(42L);
    }

    @Test
    @DisplayName("sweepStaleRuns：pending 且 created_at 过期 → ended/restarted，payload 带 from_state=pending")
    void sweepStaleRuns_closesStalePendingRun() {
        Map<String, Object> row = new HashMap<>();
        row.put("run_id", "r-5");
        row.put("task_id", 42L);
        row.put("state", "pending");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-5"), eq("pending"))).thenReturn(1);

        int swept = service.sweepStaleRuns(90);

        assertEquals(1, swept);
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("ended_reason")),
                eq("restarted"), eq("r-5"), eq("pending"));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_events")),
                eq(42L), eq("r-5"), eq("run_ended"),
                eq("{\"ended_reason\":\"restarted\",\"from_state\":\"pending\"}"), eq("system"));
        verify(taskDispatchLimiter).release(42L);
    }

    @Test
    @DisplayName("sweepStaleRuns：pending 子任务 run 的父任务仍有 active run → 跳过收口（D4 豁免）")
    void sweepStaleRuns_pendingSubtaskWithActiveParent_skipped() {
        Map<String, Object> row = new HashMap<>();
        row.put("run_id", "r-6");
        row.put("task_id", 42L);
        row.put("state", "pending");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.queryForObject(anyString(), eq(Integer.class), eq(42L))).thenReturn(1);

        int swept = service.sweepStaleRuns(90);

        assertEquals(0, swept, "父任务 active 时排队子任务 run 不得被收口");
        verify(jdbcTemplate, never()).update(
                argThat(sql -> sql.contains("ended_reason")),
                eq("restarted"), eq("r-6"), eq("pending"));
        verify(taskDispatchLimiter, never()).release(42L);
    }

    // ---------------------- 真实 MySQL 集成测 ----------------------

    private static JdbcTemplate realJdbc;
    private static TaskRunService realService;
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
            JdbcTemplate jdbc = new JdbcTemplate(dataSource);
            jdbc.queryForObject("SELECT 1", Integer.class);

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskRunMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            TaskRunMapper mapper = new SqlSessionTemplate(factory).getMapper(TaskRunMapper.class);

            realJdbc = jdbc;
            realService = new TaskRunService(mapper, jdbc, new TaskDispatchLimiter(jdbc, 12, 3));
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：同一任务重复 startRun 只 1 个 active run")
    void realDb_repeatStartRun_onlyOneActive() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        Task task = task(taskId);
        try {
            TaskRun first = realService.startRun(task);
            assertEquals(1, first.getAttemptNo());
            assertEquals("pending", first.getState());

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> realService.startRun(task));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());

            Integer active = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_runs WHERE task_id = ? AND state IN ('pending','running')",
                    Integer.class, taskId);
            assertEquals(1, active, "同一任务只能有 1 个 active run");

            Integer total = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_runs WHERE task_id = ?", Integer.class, taskId);
            assertEquals(1, total, "被拒绝的派发不得插入新 run");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：心跳过期的 running run 被 sweep 为 ended/restarted，并写 task_events")
    void realDb_sweepStaleRun_marksRestarted() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'running', DATE_SUB(NOW(), INTERVAL 3 MINUTE),"
                            + "         DATE_SUB(NOW(), INTERVAL 2 MINUTE), NOW(), NOW())",
                    runId, taskId);

            int swept = realService.sweepStaleRuns(90);
            assertTrue(swept >= 1, "本轮至少应收口本次插入的 stale run，实际=" + swept);

            Map<String, Object> row = realJdbc.queryForMap(
                    "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", row.get("state"));
            assertEquals("restarted", row.get("ended_reason"));

            Integer events = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_events WHERE run_id = ? AND event_type = 'run_ended'",
                    Integer.class, runId);
            assertEquals(1, events, "sweep 必须写 1 条 run_ended 事件");

            String payload = realJdbc.queryForObject(
                    "SELECT payload FROM task_events WHERE run_id = ? AND event_type = 'run_ended'",
                    String.class, runId);
            assertNotNull(payload);
            assertTrue(payload.contains("restarted"), "payload 应含 ended_reason=restarted，实际=" + payload);
            assertTrue(payload.contains("from_state"), "payload 应含 from_state，实际=" + payload);
            assertTrue(payload.contains("running"), "payload 应含 from_state=running，实际=" + payload);
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：pending 超时（created_at=NOW()-120s）被 sweep 为 ended/restarted，payload 含 from_state=pending")
    void realDb_sweepStalePendingRun_marksRestarted() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'pending', DATE_SUB(NOW(), INTERVAL 120 SECOND), NOW())",
                    runId, taskId);

            int swept = realService.sweepStaleRuns(90);
            assertTrue(swept >= 1, "本轮至少应收口本次插入的 stale pending run，实际=" + swept);

            Map<String, Object> row = realJdbc.queryForMap(
                    "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", row.get("state"));
            assertEquals("restarted", row.get("ended_reason"));

            String payload = realJdbc.queryForObject(
                    "SELECT payload FROM task_events WHERE run_id = ? AND event_type = 'run_ended'",
                    String.class, runId);
            assertNotNull(payload);
            assertTrue(payload.contains("\"from_state\": \"pending\"")
                            || payload.contains("\"from_state\":\"pending\""),
                    "payload 应含 from_state=pending，实际=" + payload);
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：失联 running run 收口后，executing 任务收敛为 error")
    void realDb_sweepStaleRunningRun_convergesExecutingTaskToError() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            insertTaskWithStatus(taskId, "executing");
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'running', DATE_SUB(NOW(), INTERVAL 3 MINUTE),"
                            + "         DATE_SUB(NOW(), INTERVAL 2 MINUTE), NOW(), NOW())",
                    runId, taskId);

            int swept = realService.sweepStaleRuns(90);
            assertTrue(swept >= 1, "本轮至少应收口本次插入的 stale run，实际=" + swept);

            String status = realJdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId);
            assertEquals("error", status, "失联 run 收口且无 active run 时 executing 任务必须收敛为 error");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：失联 pending run 收口后，executing 任务同样收敛为 error")
    void realDb_sweepStalePendingRun_convergesExecutingTaskToError() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            insertTaskWithStatus(taskId, "executing");
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'pending', DATE_SUB(NOW(), INTERVAL 120 SECOND), NOW())",
                    runId, taskId);

            int swept = realService.sweepStaleRuns(90);
            assertTrue(swept >= 1, "本轮至少应收口本次插入的 stale pending run，实际=" + swept);

            String status = realJdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId);
            assertEquals("error", status, "失联 pending run 收口且无 active run 时 executing 任务必须收敛为 error");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：父任务仍有 active run 时，排队超时的子任务 pending run 不被收口（D4）")
    void realDb_sweepStalePendingSubtask_keepsWhileParentActive() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        long childId = uniqueTaskId();
        String parentRunId = UUID.randomUUID().toString();
        String childRunId = UUID.randomUUID().toString();
        try {
            insertTaskWithStatus(parentId, "executing");
            insertSubtask(childId, parentId);
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'running', NOW(), NOW(), NOW(), NOW())",
                    parentRunId, parentId);
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'pending', DATE_SUB(NOW(), INTERVAL 300 SECOND), NOW())",
                    childRunId, childId);

            realService.sweepStaleRuns(90);

            Map<String, Object> child = realJdbc.queryForMap(
                    "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", childRunId);
            assertEquals("pending", child.get("state"), "父任务 active 时排队子任务 run 不得被收口");
            assertNull(child.get("ended_reason"));
            String childStatus = realJdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, childId);
            assertEquals("created", childStatus, "排队子任务的任务状态不得被扫描器改写");

            // 父 run 结束（Python 失联/编排结束）后，子任务 run 失去豁免，下一轮按常规收口
            realJdbc.update(
                    "UPDATE task_runs SET state = 'ended', ended_reason = 'completed',"
                            + " ended_at = NOW(), updated_at = NOW() WHERE run_id = ?",
                    parentRunId);
            realService.sweepStaleRuns(90);

            Map<String, Object> sweptChild = realJdbc.queryForMap(
                    "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", childRunId);
            assertEquals("ended", sweptChild.get("state"), "父 run 结束后子任务 pending run 应被收口");
            assertEquals("restarted", sweptChild.get("ended_reason"));
        } finally {
            cleanup(childId);
            cleanup(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：waiting_input 任务即使有失联 run 收口也保持 waiting_input")
    void realDb_sweepStaleRun_keepsWaitingInputTask() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            insertTaskWithStatus(taskId, "waiting_input");
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'running', DATE_SUB(NOW(), INTERVAL 3 MINUTE),"
                            + "         DATE_SUB(NOW(), INTERVAL 2 MINUTE), NOW(), NOW())",
                    runId, taskId);

            int swept = realService.sweepStaleRuns(90);
            assertTrue(swept >= 1, "本轮至少应收口本次插入的 stale run，实际=" + swept);

            Map<String, Object> runRow = realJdbc.queryForMap(
                    "SELECT state FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", runRow.get("state"));
            String status = realJdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, taskId);
            assertEquals("waiting_input", status, "waiting_input 任务不得被扫描器覆盖");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：pending run 首次心跳写 1 条 run_started，第二次心跳不重复写")
    void realDb_heartbeat_writesRunStartedOnce() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'pending', NOW(), NOW())",
                    runId, taskId);

            assertTrue(realService.heartbeat(taskId, runId, null, "host-a"));
            assertTrue(realService.heartbeat(taskId, runId, null, "host-a"));

            Map<String, Object> row = realJdbc.queryForMap(
                    "SELECT state, started_at, heartbeat_at, host FROM task_runs WHERE run_id = ?",
                    runId);
            assertEquals("running", row.get("state"));
            assertNotNull(row.get("started_at"), "首次心跳必须补 started_at");
            assertNotNull(row.get("heartbeat_at"));
            assertEquals("host-a", row.get("host"));

            Integer started = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_events WHERE run_id = ? AND event_type = 'run_started'",
                    Integer.class, runId);
            assertEquals(1, started, "首次心跳恰好写 1 条 run_started，第二次不得重复");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：running 但 heartbeat_at=NULL、started_at=NOW()-120s 也被 sweep（NULL 兜底）")
    void realDb_sweepRunningWithoutHeartbeat_usesStartedAt() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'running', DATE_SUB(NOW(), INTERVAL 120 SECOND),"
                            + "         NULL, NOW(), NOW())",
                    runId, taskId);

            int swept = realService.sweepStaleRuns(90);
            assertTrue(swept >= 1, "heartbeat_at=NULL 的 running run 必须被 started_at 兜底收口，实际=" + swept);

            Map<String, Object> row = realJdbc.queryForMap(
                    "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", runId);
            assertEquals("ended", row.get("state"));
            assertEquals("restarted", row.get("ended_reason"));

            String payload = realJdbc.queryForObject(
                    "SELECT payload FROM task_events WHERE run_id = ? AND event_type = 'run_ended'",
                    String.class, runId);
            assertNotNull(payload);
            assertTrue(payload.contains("\"from_state\": \"running\"")
                            || payload.contains("\"from_state\":\"running\""),
                    "payload 应含 from_state=running，实际=" + payload);
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 工具 ----------------------

    /** 生成不与真实数据冲突的 task_id（BIGINT UNSIGNED 范围内）。 */
    private static long uniqueTaskId() {
        return 9_000_000_000L + Math.floorMod(System.nanoTime(), 1_000_000_000L);
    }

    /** 复用 dev 库已有 agent/user 满足 tasks 外键；无可用 agent 时以 Assumption 跳过。 */
    private static void insertTaskWithStatus(long taskId, String status) {
        List<Map<String, Object>> agents = realJdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过任务收敛测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        realJdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, 'd3-watchdog-test', 'x', 'text', 'goal', '/tmp', ?)",
                taskId, "d3-" + taskId, userId, agentId, status);
    }

    /** 插入一条子任务行（{@code parent_task_id} 指向给定父任务），复用 dev 库已有 agent/user。 */
    private static void insertSubtask(long taskId, long parentTaskId) {
        List<Map<String, Object>> agents = realJdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过子任务排队豁免测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        realJdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, parent_task_id)"
                        + " VALUES (?, ?, ?, ?, 'd4-subtask-test', 'x', 'text', 'goal', '/tmp', 'created', ?)",
                taskId, "d4-" + taskId, userId, agentId, parentTaskId);
    }

    private static void cleanup(long taskId) {
        realJdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}
