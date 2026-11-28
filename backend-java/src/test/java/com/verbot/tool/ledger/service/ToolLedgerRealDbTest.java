package com.verbot.tool.ledger.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.event.service.EventStore;
import com.verbot.testsupport.RealDbTestSupport;
import com.verbot.tool.ledger.config.ToolLedgerProperties;
import com.verbot.tool.ledger.dto.InternalToolAttemptFinishRequest;
import com.verbot.tool.ledger.dto.InternalToolAttemptStartRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionCreateRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionFinishRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionListData;
import com.verbot.tool.ledger.dto.ToolAttemptView;
import com.verbot.tool.ledger.dto.ToolExecutionView;
import com.verbot.tool.ledger.entity.ToolExecution;
import com.verbot.tool.ledger.entity.ToolExecutionAttempt;
import com.verbot.tool.ledger.mapper.ToolExecutionAttemptMapper;
import com.verbot.tool.ledger.mapper.ToolExecutionMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.function.Executable;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 工具执行账本 RealDb 测试（C3-J）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖 Gate 语义：同键幂等、并发创建单行、attempt 唯一/幂等、旧 attempt 不覆盖新 attempt、
 * execution 终态不可逆/幂等、unknown 同事务单事件、跨任务隔离 + 软删 404、查询过滤/排序、
 * 开关 503。事务边界用 {@link TransactionTemplate} 显式模拟生产 {@code @Transactional}
 * （手工装配、无 Spring 容器，与 HarnessJobRealDbTest 同法）。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例前清理
 * 本测试创建的 task 行关联的 {@code tool_executions/tool_execution_attempts/task_events}。
 * 表缺失（未跑 C3-C 迁移）时显式 skip 并输出原因，不用 H2 冒充。</p>
 */
class ToolLedgerRealDbTest {

    private static final SecureRandom RANDOM = new SecureRandom();

    private static JdbcTemplate jdbc;

    private static ToolExecutionMapper executionMapper;

    private static ToolExecutionAttemptMapper attemptMapper;

    private static ToolLedgerService service;

    private static TransactionTemplate tx;

    private static ToolLedgerProperties properties;

    private static long taskMain;

    private static long taskOtherUser;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    private static final List<Long> createdTaskIds = new ArrayList<>();

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, ToolExecution.class);
        TableInfoHelper.initTableInfo(assistant, ToolExecutionAttempt.class);

        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(ToolExecutionMapper.class);
            configuration.addMapper(ToolExecutionAttemptMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);
            executionMapper = template.getMapper(ToolExecutionMapper.class);
            attemptMapper = template.getMapper(ToolExecutionAttemptMapper.class);
            jdbc = jdbcTemplate;

            Integer tables = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()"
                            + " AND table_name IN ('tool_executions','tool_execution_attempts')",
                    Integer.class);
            if (tables == null || tables < 2) {
                unavailableReason = "缺少 C3-C 迁移表（tool_executions/tool_execution_attempts），"
                        + "请先应用 database/migrations/2026-11-28_tool_ledger.sql";
                dbAvailable = false;
                return;
            }

            properties = new ToolLedgerProperties();
            properties.setEnabled(true);
            service = new ToolLedgerService(executionMapper, attemptMapper,
                    new EventStore(jdbcTemplate), properties, new ObjectMapper());
            tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));

            taskMain = createTask(RealDbTestSupport.BASELINE_USER_ID,
                    RealDbTestSupport.BASELINE_AGENT_ID, "c3j-main");
            taskOtherUser = createTask(RealDbTestSupport.OTHER_USER_ID,
                    RealDbTestSupport.OTHER_AGENT_ID, "c3j-other");
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanup() {
        if (!dbAvailable) {
            return;
        }
        cleanupLedgerRows();
        for (Long taskId : createdTaskIds) {
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_event_streams WHERE stream_id = ?", "task:" + taskId);
            jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        }
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        properties.setEnabled(true);
        jdbc.update("UPDATE tasks SET is_deleted = 0 WHERE id IN (?, ?)", taskMain, taskOtherUser);
        cleanupLedgerRows();
    }

    // ==================================================================
    // create：幂等 / 并发 / 冲突 / 归属
    // ==================================================================

    @Test
    @DisplayName("创建幂等：同 key 返回同一 execution，首写字段不被覆盖，不写事件")
    void create_idempotent() {
        String key = randomHex();
        String hash = randomHex();
        ToolExecutionView first = inTx(() -> service.create(createRequest(taskMain, "run-idem",
                3, "call-idem", "file_read", key, hash, "preview-first", "transient", 3)));
        ToolExecutionView second = inTx(() -> service.create(createRequest(taskMain, "run-idem",
                3, "call-idem", "file_read", key, hash, "preview-second", "never", 1)));

        assertEquals(first.executionId(), second.executionId());
        assertEquals("pending", second.state());
        assertEquals(0, second.attemptCount());
        assertEquals("preview-first", second.argsPreview(), "重复创建不得覆盖首写字段");
        assertEquals("transient", second.retryMode(), "策略快照以首写为准");
        assertEquals(3, second.maxAttempts());
        assertEquals(1L, countExecutions(taskMain));
        assertEquals(0, countEvents("tool_retry_scheduled"),
                "创建端点不发事件（契约只定义 retry/unknown 两个事件）");
    }

    @Test
    @DisplayName("并发创建：4 线程同 key，只落一行，全部返回同一 execution_id")
    void create_concurrentSingleRow() throws Exception {
        String key = randomHex();
        String hash = randomHex();
        InternalToolExecutionCreateRequest request = createRequest(taskMain, "run-concurrent",
                1, "call-concurrent", "shell_exec", key, hash, "preview", "never", 1);

        ExecutorService pool = Executors.newFixedThreadPool(4);
        CountDownLatch ready = new CountDownLatch(4);
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (int i = 0; i < 4; i++) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    return inTx(() -> service.create(request)).executionId();
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            Set<String> ids = new HashSet<>();
            for (Future<String> future : futures) {
                ids.add(future.get(30, TimeUnit.SECONDS));
            }
            assertEquals(1, ids.size(), "同 key 并发创建必须收敛到同一 execution：" + ids);
            assertEquals(1L, countExecutions(taskMain));
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    @DisplayName("幂等键冲突：同 key 不同坐标/args_hash → 409 TOOL_LEDGER_CONFLICT")
    void create_conflictOnCoordinates() {
        String key = randomHex();
        String hash = randomHex();
        inTx(() -> service.create(createRequest(taskMain, "run-conflict", 1, "call-a",
                "file_read", key, hash, "p", "never", 1)));

        ToolLedgerException toolCall = expectFailure(() -> inTx(() -> service.create(
                        createRequest(taskMain, "run-conflict", 1, "call-b", "file_read",
                                key, hash, "p", "never", 1))),
                "TOOL_LEDGER_CONFLICT");
        assertEquals(409, toolCall.getStatus().value());

        expectFailure(() -> inTx(() -> service.create(createRequest(taskMain, "run-conflict",
                        1, "call-a", "file_read", key, randomHex(), "p", "never", 1))),
                "TOOL_LEDGER_CONFLICT");

        expectFailure(() -> inTx(() -> service.create(createRequest(taskOtherUser,
                        "run-conflict", 1, "call-a", "file_read", key, hash, "p", "never", 1))),
                "TOOL_LEDGER_CONFLICT");
        assertEquals(1L, countExecutions(taskMain));
        assertEquals(0L, countExecutions(taskOtherUser));
    }

    @Test
    @DisplayName("归属/隔离：任务不存在或软删 → 404；不同任务查询互不串台")
    void create_taskScopeAndIsolation() {
        expectFailure(() -> inTx(() -> service.create(createRequest(999_999_999L, "run-x",
                0, "call-x", "file_read", randomHex(), randomHex(), "", "never", 1))),
                "TOOL_EXECUTION_NOT_FOUND");

        ToolExecutionView mine = inTx(() -> service.create(createRequest(taskMain, "run-iso",
                0, "call-mine", "file_read", randomHex(), randomHex(), "", "never", 1)));
        ToolExecutionView other = inTx(() -> service.create(createRequest(taskOtherUser,
                "run-iso", 0, "call-other", "file_read", randomHex(), randomHex(), "", "never", 1)));
        assertEquals(taskMain, mine.taskId());
        assertEquals(taskOtherUser, other.taskId());

        InternalToolExecutionListData mineList = service.list(taskMain, null, null);
        assertEquals(1, mineList.executions().size());
        assertEquals(mine.executionId(), mineList.executions().get(0).executionId());
        InternalToolExecutionListData otherList = service.list(taskOtherUser, null, null);
        assertEquals(1, otherList.executions().size());
        assertEquals(other.executionId(), otherList.executions().get(0).executionId());

        jdbc.update("UPDATE tasks SET is_deleted = 1 WHERE id = ?", taskMain);
        try {
            expectFailure(() -> inTx(() -> service.create(createRequest(taskMain, "run-iso",
                    1, "call-after-delete", "file_read", randomHex(), randomHex(), "",
                    "never", 1))), "TOOL_EXECUTION_NOT_FOUND");
            expectFailure(() -> service.list(taskMain, null, null), "TOOL_EXECUTION_NOT_FOUND");
        } finally {
            jdbc.update("UPDATE tasks SET is_deleted = 0 WHERE id = ?", taskMain);
        }
    }

    // ==================================================================
    // attempt：唯一 / 幂等 / 状态机 / 事件
    // ==================================================================

    @Test
    @DisplayName("attempt 开始：同序号幂等、非下序号/已 running 开新 attempt → 409，失败后 retry_wait + 重试事件")
    void attemptStart_idempotentAndRetryEvent() {
        ToolExecutionView execution = createExecution(taskMain, "transient", 3);
        String id = execution.executionId();

        ToolAttemptView first = inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, "worker-a", "token-a", null, null)));
        assertEquals(1, first.attemptNo());
        assertEquals("running", first.state());

        ToolAttemptView again = inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, "worker-a", "token-a", null, null)));
        assertEquals(first.attemptId(), again.attemptId(), "同序号重复开始幂等");
        assertEquals(first.startedAt(), again.startedAt(), "幂等不重置 started_at");
        assertEquals(1L, countAttempts(id));

        ToolExecution running = executionMapper.selectByExecutionId(id);
        assertEquals("running", running.getState());
        assertEquals(1, running.getAttemptCount());

        expectFailure(() -> inTx(() -> service.startAttempt(id,
                        new InternalToolAttemptStartRequest(2, "worker-a", "token-a", null, null))),
                "TOOL_EXECUTION_STATE_CONFLICT");
        expectFailure(() -> inTx(() -> service.startAttempt(id,
                        new InternalToolAttemptStartRequest(3, "worker-a", "token-a", null, null))),
                "TOOL_EXECUTION_STATE_CONFLICT");

        ToolAttemptView failed = inTx(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("failed", null, "RetryableTransient", null)));
        assertEquals("failed", failed.state());
        assertNotNull(failed.finishedAt());
        assertNotNull(failed.durationMs(), "Java 以 started_at/finished_at 差值落库");
        ToolExecution retryWait = executionMapper.selectByExecutionId(id);
        assertEquals("retry_wait", retryWait.getState(), "策略仍可重试 → 非终态 retry_wait");
        assertNull(retryWait.getFinishedAt(), "retry_wait 不写 finished_at");

        ToolAttemptView secondAttempt = inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(2, "worker-b", "token-b",
                        null, 250)));
        assertEquals(2, secondAttempt.attemptNo());
        ToolExecution runningAgain = executionMapper.selectByExecutionId(id);
        assertEquals("running", runningAgain.getState());
        assertEquals(2, runningAgain.getAttemptCount());

        List<Map<String, Object>> retryEvents = jdbc.queryForList(
                "SELECT event_type, payload, event_id FROM task_events"
                        + " WHERE task_id = ? AND event_type = 'tool_retry_scheduled'", taskMain);
        assertEquals(1, retryEvents.size());
        Map<String, Object> payload = parsePayload(retryEvents.get(0).get("payload"));
        assertEquals(id, payload.get("execution_id"));
        assertEquals("file_read", payload.get("tool"));
        assertEquals(2, ((Number) payload.get("attempt_no")).intValue());
        assertEquals("RetryableTransient", payload.get("error_class"),
                "缺省回填上一 attempt 的 error_class");
        assertEquals(250, ((Number) payload.get("delay_ms")).intValue());
        assertFalse(payload.containsKey("args_preview"), "事件 payload 只允许短字段");
        String expectedEventId = EventStore.computeEventId("java", "tool_retry_scheduled",
                "tool_execution:" + id + ":retry_scheduled:2");
        assertEquals(expectedEventId, retryEvents.get(0).get("event_id"));

        ToolAttemptView secondAgain = inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(2, "worker-b", "token-b", null, 250)));
        assertEquals(secondAttempt.attemptId(), secondAgain.attemptId());
        assertEquals(1, countEvents("tool_retry_scheduled"), "幂等开始不重复写事件");
        assertEquals(2L, countAttempts(id));
    }

    @Test
    @DisplayName("attempt 并发开始：同序号只落一行")
    void attemptStart_concurrentSingleRow() throws Exception {
        ToolExecutionView execution = createExecution(taskMain, "transient", 3);
        String id = execution.executionId();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (int i = 0; i < 2; i++) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    return inTx(() -> service.startAttempt(id,
                            new InternalToolAttemptStartRequest(1, "worker-a", "token-a",
                                    null, null))).attemptId();
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            Set<String> attemptIds = new HashSet<>();
            for (Future<String> future : futures) {
                attemptIds.add(future.get(30, TimeUnit.SECONDS));
            }
            assertEquals(1, attemptIds.size(), "同序号并发开始必须收敛到同一 attempt");
            assertEquals(1L, countAttempts(id));
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    @DisplayName("旧 attempt：被新 attempt 取代后回写 → 409，不覆盖 execution/attempt 状态")
    void attemptFinish_staleDoesNotOverwriteNew() {
        ToolExecutionView execution = createExecution(taskMain, "transient", 3);
        String id = execution.executionId();
        inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, "worker-a", "token-a", null, null)));

        // execution 先被收口为 failed（允许），随后重试开始 attempt 2
        inTx(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("failed", null, null,
                        "NonRetryable", "tool_failed", "boom")));
        ToolAttemptView second = inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(2, "worker-b", "token-b", null, null)));
        assertEquals("running", second.state());

        expectFailure(() -> inTx(() -> service.finishAttempt(id, 1,
                        new InternalToolAttemptFinishRequest("succeeded", 10, null, "job:1"))),
                "TOOL_ATTEMPT_STALE");

        ToolExecutionAttempt oldAttempt = attemptMapper.selectByNo(id, 1);
        assertEquals("running", oldAttempt.getState(), "旧 attempt 不得被迟到回写覆盖");
        assertNull(oldAttempt.getFinishedAt());
        ToolExecution stored = executionMapper.selectByExecutionId(id);
        assertEquals("running", stored.getState(), "旧 attempt 回写不得改变 execution 状态");

        ToolAttemptView latest = inTx(() -> service.finishAttempt(id, 2,
                new InternalToolAttemptFinishRequest("succeeded", 20, null, "job:2")));
        assertEquals("succeeded", latest.state());
        assertEquals(2, latest.attemptNo());
    }

    @Test
    @DisplayName("attempt 终态幂等：重复同终态 200 且不改时间；改写其它终态 → 409")
    void attemptFinish_terminalIdempotent() {
        ToolExecutionView execution = createExecution(taskMain, "never", 1);
        String id = execution.executionId();
        inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, "worker-a", "token-a", null, null)));

        ToolAttemptView first = inTx(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("succeeded", 5, null, "job:ok")));
        ToolAttemptView again = inTx(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("succeeded", 999, null, "job:other")));
        assertEquals(first.finishedAt(), again.finishedAt(), "幂等返回落库时间");
        assertEquals(first.durationMs(), again.durationMs(), "幂等不采信新的 duration 提示");
        assertEquals("job:ok", again.resultRef(), "幂等不覆盖已有 result_ref");

        expectFailure(() -> inTx(() -> service.finishAttempt(id, 1,
                        new InternalToolAttemptFinishRequest("failed", 1, "NonRetryable", null))),
                "TOOL_ATTEMPT_STALE");
    }

    // ==================================================================
    // execution finish：终态不可逆 / unknown 事件 / attempt_count
    // ==================================================================

    @Test
    @DisplayName("execution 终态：同终态幂等、异终态 409；attempt_count 按实际行数收敛")
    void executionFinish_terminalAndAttemptCount() {
        ToolExecutionView execution = createExecution(taskMain, "transient", 3);
        String id = execution.executionId();
        inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, null, null, null, null)));
        inTx(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("failed", null, "RetryableTransient", null)));
        inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(2, null, null, null, null)));

        ToolExecutionView failed = inTx(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("failed", 0, null,
                        "NonRetryable", "tool_failed", "boom")));
        assertEquals("failed", failed.state());
        assertEquals(2, failed.attemptCount(), "不采信更小的 attempt_count 提示");
        assertNotNull(failed.finishedAt());

        ToolExecutionView repeat = inTx(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("failed", 0, null,
                        "NonRetryable", "tool_failed", "boom")));
        assertEquals(failed.finishedAt(), repeat.finishedAt(), "重复同终态幂等");

        expectFailure(() -> inTx(() -> service.finishExecution(id,
                        new InternalToolExecutionFinishRequest("succeeded", 2, null,
                                null, null, null))),
                "TOOL_EXECUTION_STATE_CONFLICT");
        expectFailure(() -> inTx(() -> service.finishExecution(id,
                        new InternalToolExecutionFinishRequest("retry_wait", null, null,
                                null, null, null))),
                null);
    }

    @Test
    @DisplayName("unknown：attempt 级不发 execution 事件；finish unknown 单事件、幂等、不可逆")
    void executionUnknown_singleEvent() {
        ToolExecutionView execution = createExecution(taskMain, "transient", 3);
        String id = execution.executionId();
        String secretPreview = "SECRET_PREVIEW_MUST_NOT_LEAK";
        jdbc.update("UPDATE tool_executions SET args_preview = ? WHERE execution_id = ?",
                secretPreview, id);
        inTx(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, null, null, null, null)));

        ToolAttemptView attempt = inTx(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("unknown", null, "OutcomeUnknown", null)));
        assertEquals("unknown", attempt.state());
        assertEquals("running", executionMapper.selectByExecutionId(id).getState(),
                "attempt 级 unknown 不直接收敛 execution");
        assertEquals(0, countEvents("tool_execution_unknown"),
                "attempt 级 unknown 不得重复发 execution 级事件");

        ToolExecutionView unknown = inTx(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("unknown", 1, "job:unknown",
                        "OutcomeUnknown", "side_effect_uncertain", "outcome unknown")));
        assertEquals("unknown", unknown.state());
        assertNotNull(unknown.finishedAt(), "unknown 也写 finished_at");

        List<Map<String, Object>> events = jdbc.queryForList(
                "SELECT payload, event_id FROM task_events"
                        + " WHERE task_id = ? AND event_type = 'tool_execution_unknown'", taskMain);
        assertEquals(1, events.size());
        Map<String, Object> payload = parsePayload(events.get(0).get("payload"));
        assertEquals(id, payload.get("execution_id"));
        assertEquals("file_read", payload.get("tool"));
        assertEquals("side_effect_uncertain", payload.get("error_code"));
        assertFalse(String.valueOf(payload).contains(secretPreview),
                "事件 payload 不得含参数预览/正文");
        assertFalse(payload.containsKey("args_preview"), "事件 payload 只允许短字段");
        assertEquals(EventStore.computeEventId("java", "tool_execution_unknown",
                        "tool_execution:" + id + ":unknown"),
                events.get(0).get("event_id"));

        ToolExecutionView repeat = inTx(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("unknown", 1, null,
                        "OutcomeUnknown", "other_code", null)));
        assertEquals(unknown.finishedAt(), repeat.finishedAt(), "重复 unknown 幂等");
        assertEquals("side_effect_uncertain", repeat.errorCode(), "幂等不覆盖首写 error_code");
        assertEquals(1, countEvents("tool_execution_unknown"), "每 execution 至多一条");

        expectFailure(() -> inTx(() -> service.finishExecution(id,
                        new InternalToolExecutionFinishRequest("succeeded", null, null,
                                null, null, null))),
                "TOOL_EXECUTION_STATE_CONFLICT");
        expectFailure(() -> inTx(() -> service.startAttempt(id,
                        new InternalToolAttemptStartRequest(2, null, null, null, null))),
                "TOOL_EXECUTION_STATE_CONFLICT");
    }

    // ==================================================================
    // 查询 / 开关 / 校验
    // ==================================================================

    @Test
    @DisplayName("查询：task_id/state 过滤、created_at ASC 排序、limit 校验")
    void listFilters() {
        ToolExecutionView first = inTx(() -> service.create(createRequest(taskMain, "run-list",
                0, "call-list-1", "file_read", randomHex(), randomHex(), "", "never", 1)));
        ToolExecutionView second = inTx(() -> service.create(createRequest(taskMain, "run-list",
                1, "call-list-2", "file_read", randomHex(), randomHex(), "", "never", 1)));
        inTx(() -> service.create(createRequest(taskOtherUser, "run-list", 0,
                "call-list-3", "file_read", randomHex(), randomHex(), "", "never", 1)));
        // 拉开 created_at，验证稳定排序（created_at ASC, execution_id ASC）
        jdbc.update("UPDATE tool_executions SET created_at = DATE_SUB(NOW(3), INTERVAL 2 SECOND)"
                + " WHERE execution_id = ?", first.executionId());
        jdbc.update("UPDATE tool_executions SET created_at = DATE_SUB(NOW(3), INTERVAL 1 SECOND)"
                + " WHERE execution_id = ?", second.executionId());

        InternalToolExecutionListData all = service.list(taskMain, null, null);
        assertEquals(2, all.executions().size());
        assertEquals(first.executionId(), all.executions().get(0).executionId());
        assertEquals(second.executionId(), all.executions().get(1).executionId());

        assertEquals(1, service.list(taskMain, "pending", 1).executions().size());
        assertEquals(0, service.list(taskMain, "succeeded", null).executions().size());

        expectFailure(() -> service.list(taskMain, "cancelled", null), null);
        expectFailure(() -> service.list(taskMain, null, 0), null);
        expectFailure(() -> service.list(taskMain, null, 201), null);
        assertTrue(service.list(null, null, null).executions().size() <= 50,
                "默认 limit 50 不得超限");
        assertTrue(service.list(null, null, 200).executions().size() >= 2,
                "limit 200 应返回本测试的两条记录");
    }

    @Test
    @DisplayName("开关关闭：5 个端点语义的 create/list 均 503 TOOL_LEDGER_DISABLED")
    void disabled503() {
        properties.setEnabled(false);
        try {
            ToolLedgerException create = expectFailure(() -> inTx(() -> service.create(
                            createRequest(taskMain, "run-off", 0, "call-off", "file_read",
                                    randomHex(), randomHex(), "", "never", 1))),
                    "TOOL_LEDGER_DISABLED");
            assertEquals(503, create.getStatus().value());
            expectFailure(() -> service.list(taskMain, null, null), "TOOL_LEDGER_DISABLED");
        } finally {
            properties.setEnabled(true);
        }
    }

    @Test
    @DisplayName("参数校验：非法 retry_mode/error_class/state/execution_id/attempt 不存在")
    void validation() {
        expectFailure(() -> inTx(() -> service.create(createRequest(taskMain, "run-v", 0,
                        "call-v", "file_read", randomHex(), randomHex(), "", "always", 1))),
                null);
        expectFailure(() -> inTx(() -> service.create(createRequest(taskMain, "run-v", 0,
                        "call-v", "file_read", "not-hex", randomHex(), "", "never", 1))),
                null);

        ToolExecutionView execution = createExecution(taskMain, "never", 1);
        String id = execution.executionId();
        expectFailure(() -> service.startAttempt(id,
                new InternalToolAttemptStartRequest(1, null, null, "Timeout", null)), null);
        expectFailure(() -> service.startAttempt("bad/id",
                new InternalToolAttemptStartRequest(1, null, null, null, null)), null);
        expectFailure(() -> service.startAttempt(UUID.randomUUID().toString(),
                new InternalToolAttemptStartRequest(1, null, null, null, null)),
                "TOOL_EXECUTION_NOT_FOUND");
        expectFailure(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("running", null, null, null)), null);
        expectFailure(() -> service.finishAttempt(id, 1,
                new InternalToolAttemptFinishRequest("failed", null, null, null)),
                "TOOL_ATTEMPT_NOT_FOUND");
        expectFailure(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("retry_wait", null, null,
                        null, null, null)), null);
        expectFailure(() -> service.finishExecution(id,
                new InternalToolExecutionFinishRequest("succeeded", null, null,
                        "Timeout", null, null)), null);
        assertEquals("pending", executionMapper.selectByExecutionId(id).getState(),
                "非法请求不得改变状态");
    }

    // ==================================================================
    // helpers
    // ==================================================================

    private static void cleanupLedgerRows() {
        String taskIds = taskMain + "," + taskOtherUser;
        jdbc.update("DELETE a FROM tool_execution_attempts a JOIN tool_executions e"
                + " ON e.execution_id = a.execution_id WHERE e.task_id IN (" + taskIds + ")");
        jdbc.update("DELETE FROM tool_executions WHERE task_id IN (" + taskIds + ")");
        jdbc.update("DELETE FROM task_events WHERE task_id IN (" + taskIds + ")");
    }

    private static long createTask(long userId, long agentId, String prefix) {
        String title = prefix + "-" + UUID.randomUUID();
        jdbc.update("INSERT INTO tasks (user_id, agent_id, title, input_text, input_type,"
                        + " command_mode, workspace_path) VALUES (?, ?, ?, 'c3j fixture', 'text',"
                        + " 'goal', '/tmp')",
                userId, agentId, title);
        Long id = jdbc.queryForObject("SELECT id FROM tasks WHERE title = ?", Long.class, title);
        assertNotNull(id);
        createdTaskIds.add(id);
        return id;
    }

    private static InternalToolExecutionCreateRequest createRequest(long taskId, String runId,
                                                                   int stepOrder, String toolCallId,
                                                                   String tool, String key,
                                                                   String argsHash, String preview,
                                                                   String retryMode,
                                                                   int maxAttempts) {
        return new InternalToolExecutionCreateRequest(taskId, runId, stepOrder, toolCallId, tool,
                key, argsHash, preview, retryMode, maxAttempts);
    }

    private static ToolExecutionView createExecution(long taskId, String retryMode, int maxAttempts) {
        return inTx(() -> service.create(createRequest(taskId,
                "run-" + UUID.randomUUID(), 0, "call-" + UUID.randomUUID().toString().substring(0, 8),
                "file_read", randomHex(), randomHex(), "preview", retryMode, maxAttempts)));
    }

    private static long countExecutions(long taskId) {
        Long rows = jdbc.queryForObject(
                "SELECT COUNT(*) FROM tool_executions WHERE task_id = ?", Long.class, taskId);
        return rows == null ? 0L : rows;
    }

    private static long countAttempts(String executionId) {
        Long rows = jdbc.queryForObject(
                "SELECT COUNT(*) FROM tool_execution_attempts WHERE execution_id = ?",
                Long.class, executionId);
        return rows == null ? 0L : rows;
    }

    private static int countEvents(String eventType) {
        Integer rows = jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id IN (?, ?) AND event_type = ?",
                Integer.class, taskMain, taskOtherUser, eventType);
        return rows == null ? 0 : rows;
    }

    private static ToolLedgerException expectFailure(Executable action, String expectedReason) {
        ToolLedgerException ex = assertThrows(ToolLedgerException.class, action);
        if (expectedReason != null) {
            assertEquals(expectedReason, ex.getReasonCode(), ex.getMessage());
        } else {
            assertEquals(400, ex.getStatus().value(), "非法入参应为 400：" + ex.getMessage());
        }
        return ex;
    }

    private static String randomHex() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return HexFormat.of().formatHex(bytes);
    }

    /** task_events.payload 是 MySQL JSON 列（返回文本带空格），按 JSON 解析后断言字段。 */
    @SuppressWarnings("unchecked")
    private static Map<String, Object> parsePayload(Object payload) {
        try {
            return new ObjectMapper().readValue(String.valueOf(payload), Map.class);
        } catch (RuntimeException e) {
            throw new AssertionError("事件 payload 不是合法 JSON：" + payload, e);
        }
    }

    private static <T> T inTx(Supplier<T> action) {
        return tx.execute(status -> action.get());
    }
}