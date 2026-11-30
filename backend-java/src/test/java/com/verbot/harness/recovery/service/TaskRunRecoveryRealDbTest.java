package com.verbot.harness.recovery.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.harness.recovery.dto.RecoveryCreateResult;
import com.verbot.harness.recovery.entity.TaskRunRecovery;
import com.verbot.harness.recovery.mapper.TaskRunRecoveryMapper;
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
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

/**
 * 恢复记录 RealDb 测试（H3-01）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖库级语义：dedup 唯一键幂等（含并发双插）、claim 单赢家、owner/租约条件迁移、
 * 终态不可回退、(source_run_id, target_run_id) 唯一口径。手工装配 MyBatis（无 Spring 容器），
 * 与 {@code HarnessJobRealDbTest} 同法。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例用独立
 * {@code task_id}（无物理外键，不建 tasks 行），事后按 task_id 精确清理本表，不触碰基线行。
 * 若测试库尚未应用 {@code 2026-12-01_task_run_recoveries.sql}，显式 skip 并给出引导命令。</p>
 */
class TaskRunRecoveryRealDbTest {

    private static final long USER_ID = RealDbTestSupport.BASELINE_USER_ID;

    private static JdbcTemplate jdbc;

    private static TaskRunRecoveryMapper mapper;

    private static TaskRunRecoveryService service;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    /** 每用例独立 task_id（无物理外键，仅作清理维度；避开真实 tasks.id 区间）。 */
    private static long taskId;

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, TaskRunRecovery.class);

        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();
            Integer columns = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM information_schema.columns"
                            + " WHERE table_schema = DATABASE() AND table_name = 'task_run_recoveries'"
                            + "   AND column_name IN ('recovery_id','reason','policy','status')",
                    Integer.class);
            if (columns == null || columns != 4) {
                unavailableReason = "测试库缺少 task_run_recoveries/policy 列，请先运行"
                        + " scripts/test-db-init.ps1 应用 2026-12-01_task_run_recoveries.sql"
                        + " 与 2026-12-02_task_run_recoveries_policy.sql";
                dbAvailable = false;
                return;
            }

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskRunRecoveryMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(TaskRunRecoveryMapper.class);
            service = new TaskRunRecoveryService(mapper);
            jdbc = jdbcTemplate;
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        taskId = 8_800_000_000L + Math.abs(System.nanoTime() % 100_000_000L);
    }

    @AfterEach
    void cleanup() {
        if (dbAvailable) {
            jdbc.update("DELETE FROM task_run_recoveries WHERE task_id = ?", taskId);
        }
    }

    // ==================================================================
    // 幂等 create / 唯一性
    // ==================================================================

    @Test
    @DisplayName("create：同 dedup_key 重复提交只落一行；新 target 被忽略（首次提议胜出）")
    void createIdempotent() {
        String source = uuid();
        String targetFirst = uuid();
        String targetSecond = uuid();

        RecoveryCreateResult first = service.create(taskId, USER_ID, source, targetFirst,
                "waiting_input");
        RecoveryCreateResult second = service.create(taskId, USER_ID, source, targetSecond,
                "waiting_input");

        assertTrue(first.created());
        assertFalse(second.created());
        assertEquals(first.recovery().getRecoveryId(), second.recovery().getRecoveryId());
        assertEquals(targetFirst, second.recovery().getTargetRunId(), "首次 target 不被改写");

        TaskRunRecovery stored = service.get(first.recovery().getRecoveryId());
        assertEquals(RecoveryState.PENDING, stored.getStatus());
        assertEquals(0, stored.getAttempts());
        assertEquals(TaskRunRecoveryService.POLICY_WAITING_INPUT_REHANG, stored.getPolicy());
        assertEquals(64, stored.getDedupKey().length());
        assertEquals(1L, countRows());
    }

    @Test
    @DisplayName("create：并发同意图双插 → 唯一键兜底，仍只有一行且两端拿到同一 recovery_id")
    void createConcurrentSingleRow() throws Exception {
        String source = uuid();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (int i = 0; i < 2; i++) {
                String target = uuid();
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    RecoveryCreateResult result = service.create(taskId, USER_ID, source, target,
                            "clean_boundary");
                    return result.recovery().getRecoveryId() + "|" + result.created();
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new ArrayList<>();
            for (Future<String> future : futures) {
                results.add(future.get(20, TimeUnit.SECONDS));
            }
            String winnerId = results.get(0).split("\\|")[0];
            assertEquals(winnerId, results.get(1).split("\\|")[0], "幂等键必须命中同一行");
            assertEquals(1, results.stream().filter(r -> r.endsWith("|true")).count(),
                    "只能有一个 created=true：" + results);
            assertEquals(1L, countRows());
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    @DisplayName("唯一性：同 (source_run_id, target_run_id) 不同 reason → RECOVERY_RUN_PAIR_CONFLICT")
    void sourceTargetPairUnique() {
        String source = uuid();
        String target = uuid();
        service.create(taskId, USER_ID, source, target, "waiting_input");

        RecoveryException ex = assertThrows(RecoveryException.class,
                () -> service.create(taskId, USER_ID, source, target, "clean_boundary"));
        assertEquals(RecoveryException.RUN_PAIR_CONFLICT, ex.getReasonCode());
        assertEquals(1L, countRows());
    }

    // ==================================================================
    // claim / 状态机
    // ==================================================================

    @Test
    @DisplayName("claim：并发两 worker 恰好一个赢；attempts=1、claimed_by=赢家")
    void claimSingleWinner() throws Exception {
        String recoveryId = createPending();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (String worker : List.of("recovery-worker-a", "recovery-worker-b")) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    try {
                        service.claim(recoveryId, worker, 30);
                        return "ok:" + worker;
                    } catch (RecoveryException e) {
                        return "fail:" + e.getReasonCode();
                    }
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new ArrayList<>();
            for (Future<String> future : futures) {
                results.add(future.get(20, TimeUnit.SECONDS));
            }
            List<String> winners = results.stream().filter(r -> r.startsWith("ok:")).toList();
            assertEquals(1, winners.size(), "claim 必须只有一个赢家：" + results);
            assertEquals(1, results.stream().filter(r -> r.startsWith("fail:")).count());

            TaskRunRecovery stored = service.get(recoveryId);
            assertEquals(RecoveryState.CLAIMED, stored.getStatus());
            assertEquals(1, stored.getAttempts());
            String winner = winners.get(0).substring("ok:".length());
            assertEquals(winner, stored.getClaimedBy());
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    @DisplayName("状态机：pending→claimed→dispatching→running→succeeded；终态不回退、重复同态幂等")
    void stateMachineHappyPathAndTerminal() {
        String recoveryId = createPending();
        service.claim(recoveryId, "recovery-worker-a", 30);
        service.transition(recoveryId, RecoveryState.DISPATCHING, "recovery-worker-a");
        service.transition(recoveryId, RecoveryState.RUNNING, "recovery-worker-a");
        TaskRunRecovery succeeded = service.transition(recoveryId, RecoveryState.SUCCEEDED,
                "recovery-worker-a");

        assertEquals(RecoveryState.SUCCEEDED, succeeded.getStatus());
        assertNull(succeeded.getLeaseUntil(), "终态必须清空租约");
        assertEquals("recovery-worker-a", succeeded.getClaimedBy(), "claim 持有者保留审计");
        assertNotNull(succeeded.getUpdatedAt());

        TaskRunRecovery again = service.transition(recoveryId, RecoveryState.SUCCEEDED,
                "recovery-worker-a");
        assertEquals(succeeded.getRecoveryId(), again.getRecoveryId(), "同终态重复上报幂等");

        RecoveryException rollback = assertThrows(RecoveryException.class,
                () -> service.transition(recoveryId, RecoveryState.RUNNING, "recovery-worker-a"));
        assertEquals(RecoveryException.ILLEGAL_TRANSITION, rollback.getReasonCode());
        assertEquals(RecoveryState.SUCCEEDED, service.get(recoveryId).getStatus());
    }

    @Test
    @DisplayName("租约过期：迁移 → RECOVERY_LEASE_EXPIRED，状态保持 claimed；再 claim 也拒绝")
    void expiredLeaseRejected() {
        String recoveryId = createPending();
        service.claim(recoveryId, "recovery-worker-a", 30);
        jdbc.update("UPDATE task_run_recoveries SET lease_until = ? WHERE recovery_id = ?",
                LocalDateTime.now().minusSeconds(5), recoveryId);

        RecoveryException expired = assertThrows(RecoveryException.class,
                () -> service.transition(recoveryId, RecoveryState.DISPATCHING,
                        "recovery-worker-a"));
        assertEquals(RecoveryException.LEASE_EXPIRED, expired.getReasonCode());
        assertEquals(RecoveryState.CLAIMED, service.get(recoveryId).getStatus());

        RecoveryException reclaim = assertThrows(RecoveryException.class,
                () -> service.claim(recoveryId, "recovery-worker-a", 30));
        assertEquals(RecoveryException.NOT_CLAIMABLE, reclaim.getReasonCode());
    }

    @Test
    @DisplayName("非 owner：B 迁移 A 领取的记录 → RECOVERY_NOT_OWNER，状态不变")
    void nonOwnerRejected() {
        String recoveryId = createPending();
        service.claim(recoveryId, "recovery-worker-a", 30);

        RecoveryException notOwner = assertThrows(RecoveryException.class,
                () -> service.transition(recoveryId, RecoveryState.DISPATCHING,
                        "recovery-worker-b"));
        assertEquals(RecoveryException.NOT_OWNER, notOwner.getReasonCode());
        assertEquals(RecoveryState.CLAIMED, service.get(recoveryId).getStatus());
    }

    @Test
    @DisplayName("查询：findActiveBySourceRunId 只返回在途恢复，终态后为空")
    void findActiveBySourceRunId() {
        String source = uuid();
        String recoveryId = service.create(taskId, USER_ID, source, uuid(), "waiting_input")
                .recovery().getRecoveryId();

        TaskRunRecovery active = service.findActiveBySourceRunId(source);
        assertNotNull(active);
        assertEquals(recoveryId, active.getRecoveryId());

        service.claim(recoveryId, "recovery-worker-a", 30);
        service.transition(recoveryId, RecoveryState.DISPATCHING, "recovery-worker-a");
        service.transition(recoveryId, RecoveryState.RUNNING, "recovery-worker-a");
        service.transition(recoveryId, RecoveryState.SUCCEEDED, "recovery-worker-a");
        assertNull(service.findActiveBySourceRunId(source), "终态记录不算在途");
    }

    @Test
    @DisplayName("统计：countByStatus 覆盖 7 态并按增量返回真实计数")
    void countByStatus() {
        Map<String, Long> before = service.countByStatus();
        createPending();
        String second = createPending();
        service.claim(second, "recovery-worker-a", 30);

        Map<String, Long> after = service.countByStatus();
        assertEquals(7, after.size());
        assertEquals(before.get(RecoveryState.PENDING) + 1L, after.get(RecoveryState.PENDING));
        assertEquals(before.get(RecoveryState.CLAIMED) + 1L, after.get(RecoveryState.CLAIMED));
    }

    // ==================================================================
    // 夹具
    // ==================================================================

    private static String createPending() {
        String source = uuid();
        return service.create(taskId, USER_ID, source, uuid(), "waiting_input")
                .recovery().getRecoveryId();
    }

    private long countRows() {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_run_recoveries WHERE task_id = ?", Long.class, taskId);
        return count == null ? 0L : count;
    }

    private static String uuid() {
        return UUID.randomUUID().toString();
    }
}