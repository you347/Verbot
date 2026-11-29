package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskRunMapper;
import com.verbot.testsupport.RealDbTestSupport;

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
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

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

    /** canonical 事件写入（WB-3b）：与 run 业务写同事务，单测断言事件参数。 */
    @Mock
    private EventStore eventStore;

    @InjectMocks
    private TaskRunService service;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
    }

    private static Task task(long id) {
        return task(id, null);
    }

    private static Task task(long id, Long userId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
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
    @DisplayName("R-10J ensureTeamParentRun：已有 active run 直接复用，不新增 attempt")
    void ensureTeamParentRun_reusesActiveRun() {
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class), any())).thenReturn(List.of(42L));
        when(taskRunMapper.selectOne(any())).thenReturn(run("team-parent-run", 42L, "running"));

        TaskRun result = service.ensureTeamParentRun(task(42L));

        assertEquals("team-parent-run", result.getRunId());
        verify(taskRunMapper, never()).insert(any(TaskRun.class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("R-10J ensureTeamParentRun：无 active run 时创建 pending 父 run（不申请并发槽）")
    void ensureTeamParentRun_createsRunWithoutSlot() {
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class), any())).thenReturn(List.of(42L));
        when(taskRunMapper.selectOne(any())).thenReturn(null);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L))).thenReturn(0L);

        TaskRun created = service.ensureTeamParentRun(task(42L));

        assertEquals("pending", created.getState());
        assertEquals(42L, created.getTaskId());
        verify(taskRunMapper).insert(any(TaskRun.class));
        // 团队父任务只承载心跳：绝不申请并发槽（否则会挤占普通任务的执行许可）
        verify(taskDispatchLimiter, never()).tryAcquire(anyLong(), anyLong());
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

        verify(eventStore).appendBusinessEvent(argThat(e ->
                "dispatched".equals(e.eventType())
                        && Long.valueOf(42L).equals(e.taskId())
                        && created.getRunId().equals(e.runId())
                        && "system".equals(e.actor())));
    }

    @Test
    @DisplayName("startRun：无槽排队首次派发从目标 current_task_id 继承自主来源")
    void startRun_inheritsAutonomyTraceFromGoalBinding() {
        Task task = task(42L, 7L);
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class), any())).thenReturn(List.of(42L));
        when(taskRunMapper.selectOne(any())).thenReturn(null);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L))).thenReturn(0L);
        when(jdbcTemplate.queryForList(argThat(sql -> sql.contains("FROM agent_goals")),
                eq(42L), eq(7L))).thenReturn(List.of(Map.of(
                "goal_id", 99L,
                "autonomy_level", "L2")));

        TaskRun created = service.startRun(task);

        assertEquals(99L, created.getGoalId());
        assertEquals("autonomy", created.getTriggerType());
        assertEquals("L2", created.getAutonomyLevel());
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("UPDATE task_runs SET goal_id")),
                eq(99L), eq("autonomy"), eq("L2"), eq(created.getRunId()));
    }

    @Test
    @DisplayName("startRun：目标已切换后重试仍从同任务历史 run 继承自主来源")
    void startRun_inheritsAutonomyTraceFromPreviousRun() {
        Task task = task(42L, 7L);
        when(jdbcTemplate.queryForList(anyString(), eq(Long.class), any())).thenReturn(List.of(42L));
        when(taskRunMapper.selectOne(any())).thenReturn(null);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L))).thenReturn(1L);
        when(jdbcTemplate.queryForList(argThat(sql -> sql.contains("FROM agent_goals")),
                eq(42L), eq(7L))).thenReturn(List.of());
        when(jdbcTemplate.queryForList(argThat(sql -> sql.contains("FROM task_runs")),
                eq(42L))).thenReturn(List.of(Map.of(
                "goal_id", 88L,
                "trigger_type", "autonomy",
                "autonomy_level", "L3")));

        TaskRun created = service.startRun(task);

        assertEquals(2, created.getAttemptNo());
        assertEquals(88L, created.getGoalId());
        assertEquals("autonomy", created.getTriggerType());
        assertEquals("L3", created.getAutonomyLevel());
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
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "run_started".equals(e.eventType())
                        && Long.valueOf(42L).equals(e.taskId()) && "r-1".equals(e.runId())));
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
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "run_ended".equals(e.eventType())
                        && Long.valueOf(42L).equals(e.taskId()) && "r-2".equals(e.runId())));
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
    @DisplayName("heartbeat：pending run 第一次心跳 → 置 running 并写 1 条 run_started，时间取服务端 NOW()")
    void heartbeat_pendingRun_writesRunStarted() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 2, 0);
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-3", 42L, "pending"));
        when(jdbcTemplate.update(anyString(), eq("host-a"), eq("r-3"), eq(42L))).thenReturn(1);

        assertTrue(service.heartbeat(42L, "r-3", at, "host-a"));

        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("heartbeat_at = NOW()")
                        && sql.contains("state = CASE")),
                eq("host-a"), eq("r-3"), eq(42L));
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "run_started".equals(e.eventType())
                        && Long.valueOf(42L).equals(e.taskId()) && "r-3".equals(e.runId())));
    }

    @Test
    @DisplayName("heartbeat：run 已是 running → 不重复写 run_started")
    void heartbeat_alreadyRunning_doesNotRewriteRunStarted() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 2, 30);
        when(taskRunMapper.selectOne(any())).thenReturn(run("r-3", 42L, "running"));
        when(jdbcTemplate.update(anyString(), eq("host-a"), eq("r-3"), eq(42L))).thenReturn(1);

        assertTrue(service.heartbeat(42L, "r-3", at, "host-a"));

        verify(eventStore, never()).appendBusinessEvent(argThat(e ->
                "run_started".equals(e.eventType())));
    }

    @Test
    @DisplayName("heartbeat：run 不存在 → false（调用方据此返回 404）")
    void heartbeat_missingRun_returnsFalse() {
        LocalDateTime at = LocalDateTime.of(2026, 1, 1, 3, 0);
        when(jdbcTemplate.update(anyString(), org.mockito.ArgumentMatchers.<String>isNull(),
                eq("r-x"), eq(42L))).thenReturn(0);
        when(jdbcTemplate.queryForObject(anyString(), eq(Integer.class), eq("r-x"), eq(42L))).thenReturn(0);

        assertFalse(service.heartbeat(42L, "r-x", at, null));
    }

    @Test
    @DisplayName("sweepStaleRuns：running 且心跳过期 → ended/restarted，payload 带 from_state=running")
    void sweepStaleRuns_closesStaleRun() {
        Timestamp cutoff = stubCutoff();
        Map<String, Object> row = new HashMap<>();
        row.put("run_id", "r-4");
        row.put("task_id", 42L);
        row.put("state", "running");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-4"), eq("running"), eq(cutoff)))
                .thenReturn(1);

        int swept = service.sweepStaleRuns(90);

        assertEquals(1, swept);
        verify(jdbcTemplate).queryForObject(
                argThat(sql -> sql.contains("DATE_SUB(NOW(), INTERVAL ? SECOND)")),
                any(RowMapper.class), any(Object[].class));
        verify(jdbcTemplate).queryForList(
                argThat(sql -> sql.contains("COALESCE(heartbeat_at, started_at, created_at)")
                        && sql.contains("LIMIT")),
                any(Object[].class));
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("ended_reason")
                        && sql.contains("COALESCE(heartbeat_at, started_at, created_at) < ?")),
                eq("restarted"), eq("r-4"), eq("running"), eq(cutoff));
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "run_ended".equals(e.eventType()) && "r-4".equals(e.runId())
                        && e.payloadJson().contains("from_state")));
        verify(taskDispatchLimiter).release(42L);
    }

    @Test
    @DisplayName("sweepStaleRuns：pending 且 created_at 过期 → ended/restarted，payload 带 from_state=pending")
    void sweepStaleRuns_closesStalePendingRun() {
        Timestamp cutoff = stubCutoff();
        Map<String, Object> row = new HashMap<>();
        row.put("run_id", "r-5");
        row.put("task_id", 42L);
        row.put("state", "pending");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-5"), eq("pending"), eq(cutoff)))
                .thenReturn(1);

        int swept = service.sweepStaleRuns(90);

        assertEquals(1, swept);
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("ended_reason")),
                eq("restarted"), eq("r-5"), eq("pending"), eq(cutoff));
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "run_ended".equals(e.eventType()) && "r-5".equals(e.runId())
                        && e.payloadJson().contains("from_state")));
        verify(taskDispatchLimiter).release(42L);
    }

    @Test
    @DisplayName("sweepStaleRuns：SELECT 后心跳刷新导致收口 UPDATE 命中 0 行 → 不收口、不释放槽、不写事件")
    void sweepStaleRuns_heartbeatArrivedAfterSelect_keepsRun() {
        Timestamp cutoff = stubCutoff();
        Map<String, Object> row = new HashMap<>();
        row.put("run_id", "r-9");
        row.put("task_id", 42L);
        row.put("state", "running");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        // 时间守卫未命中：SELECT 之后该 run 收到了心跳
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-9"), eq("running"), eq(cutoff)))
                .thenReturn(0);

        int swept = service.sweepStaleRuns(90);

        assertEquals(0, swept, "扫描后收到心跳的 run 不得被收口");
        verify(taskDispatchLimiter, never()).release(anyLong());
        verify(jdbcTemplate, never()).update(anyString(),
                eq(42L), eq("r-9"), eq("run_ended"), anyString(), eq("system"));
    }

    @Test
    @DisplayName("sweepStaleRuns：单条写事件失败只跳过该条，后续 run 照常收口")
    void sweepStaleRuns_singleRowFailure_continuesWithOthers() {
        Timestamp cutoff = stubCutoff();
        Map<String, Object> first = new HashMap<>();
        first.put("run_id", "r-a");
        first.put("task_id", 42L);
        first.put("state", "running");
        Map<String, Object> second = new HashMap<>();
        second.put("run_id", "r-b");
        second.put("task_id", 43L);
        second.put("state", "running");
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(first, second));
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-a"), eq("running"), eq(cutoff)))
                .thenReturn(1);
        when(jdbcTemplate.update(anyString(), eq("restarted"), eq("r-b"), eq("running"), eq(cutoff)))
                .thenReturn(1);
        when(eventStore.appendBusinessEvent(argThat(e -> "r-a".equals(e.runId()))))
                .thenThrow(new RuntimeException("events down"));

        int swept = service.sweepStaleRuns(90);

        assertEquals(1, swept, "r-a 写事件失败不得中断 r-b 的收口");
        verify(taskDispatchLimiter).release(42L);
        verify(taskDispatchLimiter).release(43L);
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "r-b".equals(e.runId()) && "run_ended".equals(e.eventType())));
    }

    @Test
    @DisplayName("sweepStaleRuns：pending 子任务 run 的父任务仍有 active run → 跳过收口（D4 豁免）")
    void sweepStaleRuns_pendingSubtaskWithActiveParent_skipped() {
        stubCutoff();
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
                eq("restarted"), eq("r-6"), eq("pending"), any());
        verify(taskDispatchLimiter, never()).release(42L);
    }

    /** 固定扫描阈值（服务端时钟在单测里无 DB，返回固定值便于断言参数传递）。 */
    private Timestamp stubCutoff() {
        Timestamp cutoff = Timestamp.valueOf(LocalDateTime.of(2026, 1, 1, 0, 0));
        when(jdbcTemplate.queryForObject(anyString(), any(RowMapper.class), any(Object[].class)))
                .thenReturn(cutoff);
        return cutoff;
    }

    // ---------------------- 真实 MySQL 集成测 ----------------------

    private static JdbcTemplate realJdbc;
    private static TaskRunService realService;
    private static DataSource realDataSource;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        if (!RealDbTestSupport.isAvailable()) {
            dbUnavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbc = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskRunMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            TaskRunMapper mapper = new SqlSessionTemplate(factory).getMapper(TaskRunMapper.class);

            realJdbc = jdbc;
            realDataSource = dataSource;
            realService = new TaskRunService(mapper, jdbc, new TaskDispatchLimiter(jdbc, 12, 3),
                    new EventStore(jdbc));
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

    @Test
    @DisplayName("真实 MySQL：心跳忽略客户端时间，heartbeat_at/started_at 一律取服务端 NOW()")
    void realDb_heartbeat_ignoresClientClock() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'pending', NOW(), NOW())",
                    runId, taskId);

            // 客户端时钟严重偏慢（2025-01-01）：若仍按客户端时间落库，心跳会被当成过期
            assertTrue(realService.heartbeat(taskId, runId, LocalDateTime.of(2025, 1, 1, 0, 0), "host-b"));

            Map<String, Object> row = realJdbc.queryForMap(
                    "SELECT TIMESTAMPDIFF(SECOND, heartbeat_at, NOW()) AS hb,"
                            + " TIMESTAMPDIFF(SECOND, started_at, NOW()) AS st"
                            + " FROM task_runs WHERE run_id = ?", runId);
            int hb = ((Number) row.get("hb")).intValue();
            int st = ((Number) row.get("st")).intValue();
            assertTrue(hb >= 0 && hb <= 60, "heartbeat_at 必须取服务端 NOW()，实际落后 " + hb + "s");
            assertTrue(st >= 0 && st <= 60, "started_at 必须取服务端 NOW()，实际落后 " + st + "s");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：扫描 SELECT 后、收口 UPDATE 前刷新 heartbeat_at → 该 run 不被收口（TOCTOU 守卫）")
    void realDb_sweep_heartbeatRefreshedAfterSelect_keepsRun() throws Exception {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            // created_at 取极早值：确保该 run 排在 ORDER BY created_at ASC 的首位，
            // 第一条收口 UPDATE 一定是本用例的 run（否则被 LIMIT/前序行挤掉会变成空跑）
            realJdbc.update(
                    "INSERT INTO task_runs"
                            + " (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at)"
                            + " VALUES (?, ?, 1, 'running', DATE_SUB(NOW(), INTERVAL 3 MINUTE),"
                            + "         DATE_SUB(NOW(), INTERVAL 2 MINUTE), '1970-01-02 00:00:00', NOW())",
                    runId, taskId);

            try (Connection locker = realDataSource.getConnection()) {
                locker.setAutoCommit(false);
                // 先锁住该 run 行，使扫描器的收口 UPDATE 在 SELECT 之后阻塞
                try (PreparedStatement lock = locker.prepareStatement(
                        "SELECT run_id FROM task_runs WHERE run_id = ? FOR UPDATE")) {
                    lock.setString(1, runId);
                    lock.executeQuery().close();
                }
                Future<Integer> sweeping = pool.submit(() -> realService.sweepStaleRuns(90));
                awaitSweepUpdateBlocked();
                // 「SELECT 之后、UPDATE 之前」到达心跳：刷新 heartbeat_at 并提交
                try (PreparedStatement refresh = locker.prepareStatement(
                        "UPDATE task_runs SET heartbeat_at = NOW(), updated_at = NOW() WHERE run_id = ?")) {
                    refresh.setString(1, runId);
                    refresh.executeUpdate();
                }
                locker.commit();

                int swept = sweeping.get(15, TimeUnit.SECONDS);
                Map<String, Object> row = realJdbc.queryForMap(
                        "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", runId);
                assertEquals("running", row.get("state"),
                        "扫描 SELECT 后收到心跳的 run 不得被收口（本轮 swept=" + swept + "）");
                assertNull(row.get("ended_reason"));
            }
        } finally {
            pool.shutdownNow();
            cleanup(taskId);
        }
    }

    // ---------------------- 工具 ----------------------

    /** 等扫描器的收口 UPDATE 真正进入执行（此时已被行锁阻塞，SELECT 必已完成）。 */
    private static void awaitSweepUpdateBlocked() throws Exception {
        String sql = "SELECT COUNT(*) FROM information_schema.PROCESSLIST"
                + " WHERE INFO LIKE '%UPDATE task_runs SET state = ''ended''%'";
        long deadline = System.currentTimeMillis() + 15_000L;
        while (System.currentTimeMillis() < deadline) {
            Integer blocked = realJdbc.queryForObject(sql, Integer.class);
            if (blocked != null && blocked > 0) {
                return;
            }
            Thread.sleep(20L);
        }
        throw new AssertionError("等待扫描器的收口 UPDATE 进入执行超时（15s）");
    }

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
        realJdbc.update("DELETE FROM task_slots WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}
