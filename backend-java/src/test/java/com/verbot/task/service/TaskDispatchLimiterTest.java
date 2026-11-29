package com.verbot.task.service;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import com.verbot.testsupport.RealDbTestSupport;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/V5 + P5/B10 {@link TaskDispatchLimiter} 测试（真实 MySQL dev 库 3307，不 mock DB）。
 *
 * <p>覆盖 B10 验收：</p>
 * <ul>
 *   <li>同一 taskId 幂等占槽（同实例/跨实例），只 1 行；</li>
 *   <li>超全局/单用户上限被拒，事务回滚无残留行；release 重复调用不放大许可；</li>
 *   <li>两个 limiter 实例（不同 instance_id）并发占槽不超卖；</li>
 *   <li>跨实例 stop（B 释放 A 持有的任务）后槽可再申请，A 的 isHeld 立即变 false；</li>
 *   <li>heartbeat 刷新阻止回收；TTL 过期且无 active run 才回收并写 {@code slot_reclaimed}；</li>
 *   <li>启动回填幂等且只统计顶层 active run（子 run 不计入）。</li>
 * </ul>
 *
 * <p>连不上 MySQL 或未应用 B10 迁移时以 JUnit Assumption 跳过，报告如实写「未实测」。</p>
 */
class TaskDispatchLimiterTest {

    private static JdbcTemplate jdbc;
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
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();
            Integer tables = jdbcTemplate.queryForObject(
                    "SELECT COUNT(*) FROM information_schema.tables"
                            + " WHERE table_schema = DATABASE()"
                            + "   AND table_name IN ('task_slots','task_slot_scopes')",
                    Integer.class);
            if (tables == null || tables < 2) {
                dbUnavailableReason = "缺少 task_slots/task_slot_scopes，请先应用 2026-11-15_task_slots.sql";
                dbAvailable = false;
                return;
            }
            jdbcTemplate.update(
                    "INSERT IGNORE INTO task_slot_scopes (scope_key) VALUES ('global')");
            jdbc = jdbcTemplate;
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    // ---------------------- 幂等占槽 ----------------------

    @Test
    @DisplayName("真实 MySQL：同一 taskId 跨实例重复占槽幂等，只 1 行且保留首个实例")
    void realDb_sameTaskId_idempotentAcrossInstances() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long taskId = uniqueTaskId();
        TaskDispatchLimiter a = limiter(1000, 100, "b10-idem-a");
        TaskDispatchLimiter b = limiter(1000, 100, "b10-idem-b");
        try {
            assertTrue(a.tryAcquire(taskId, userId));
            assertTrue(b.tryAcquire(taskId, userId));
            assertTrue(a.tryAcquire(taskId, userId));

            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId));
            assertEquals("b10-idem-a", string(
                    "SELECT instance_id FROM task_slots WHERE task_id = ?", taskId));
            assertTrue(b.isHeld(taskId), "跨实例 isHeld 必须查 DB 看到别的实例的槽");
            assertEquals(0, count("SELECT COUNT(*) FROM task_events WHERE task_id = ?", taskId));
        } finally {
            a.release(taskId);
            cleanup(List.of(taskId));
        }
    }

    @Test
    @DisplayName("真实 MySQL：单用户上限 1，第二次被拒且事务回滚无残留；release 后可补位")
    void realDb_perUserLimit_rejectedWithoutResidual() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long first = uniqueTaskId();
        long second = uniqueTaskId();
        TaskDispatchLimiter limiter = limiter(1000, 1, "b10-per-user");
        try {
            assertTrue(limiter.tryAcquire(first, userId));
            assertFalse(limiter.tryAcquire(second, userId), "单用户上限 1，第二个必须被拒");
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", second),
                    "超限事务必须回滚，不能留下半占的槽行");
            assertFalse(limiter.isHeld(second));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events WHERE task_id = ?", second));

            limiter.release(first);
            assertTrue(limiter.tryAcquire(second, userId), "释放后应可补位");
        } finally {
            limiter.release(first);
            limiter.release(second);
            cleanup(List.of(first, second));
        }
    }

    @Test
    @DisplayName("真实 MySQL：超全局上限被拒且无残留（基线 + 2 个许可）")
    void realDb_globalLimit_rejectedWithoutResidual() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        int baseline = count("SELECT COUNT(*) FROM task_slots");
        long first = uniqueTaskId();
        long second = uniqueTaskId();
        long third = uniqueTaskId();
        TaskDispatchLimiter limiter = limiter(baseline + 2, 100, "b10-global");
        try {
            assertTrue(limiter.tryAcquire(first, uniqueUserId()));
            assertTrue(limiter.tryAcquire(second, uniqueUserId()));
            assertFalse(limiter.tryAcquire(third, uniqueUserId()), "全局已到基线 + 2，必须拒绝");
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", third));
            assertEquals(baseline + 2, count("SELECT COUNT(*) FROM task_slots"));
        } finally {
            limiter.release(first);
            limiter.release(second);
            limiter.release(third);
            cleanup(List.of(first, second, third));
        }
    }

    @Test
    @DisplayName("真实 MySQL：同一 task 重复 tryAcquire 不重复占行")
    void realDb_repeatAcquireSameTask_noDoubleCount() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long taskId = uniqueTaskId();
        TaskDispatchLimiter limiter = limiter(1000, 1, "b10-repeat");
        try {
            assertTrue(limiter.tryAcquire(taskId, userId));
            assertTrue(limiter.tryAcquire(taskId, userId));
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId));
            long other = uniqueTaskId();
            assertFalse(limiter.tryAcquire(other, userId), "重复申请不得提前耗尽许可");
            limiter.release(other);
        } finally {
            limiter.release(taskId);
            cleanup(List.of(taskId));
        }
    }

    // ---------------------- 并发与跨实例 ----------------------

    @Test
    @DisplayName("真实 MySQL：两个 limiter 实例并发抢同一用户唯一槽，恰好 1 个成功")
    void realDb_twoInstancesConcurrent_noOversell() throws Exception {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        TaskDispatchLimiter a = limiter(1000, 1, "b10-conc-a");
        TaskDispatchLimiter b = limiter(1000, 1, "b10-conc-b");
        List<Long> taskIds = new ArrayList<>();
        ExecutorService pool = Executors.newFixedThreadPool(8);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<Future<Boolean>> futures = new ArrayList<>();
            for (int i = 0; i < 8; i++) {
                long taskId = uniqueTaskId();
                taskIds.add(taskId);
                TaskDispatchLimiter target = (i % 2 == 0) ? a : b;
                futures.add(pool.submit(() -> {
                    start.await(10, TimeUnit.SECONDS);
                    return target.tryAcquire(taskId, userId);
                }));
            }
            start.countDown();
            int success = 0;
            for (Future<Boolean> future : futures) {
                if (future.get(30, TimeUnit.SECONDS)) {
                    success++;
                }
            }
            assertEquals(1, success, "单用户上限 1，并发 8 个请求只能成功 1 个（不得超卖）");
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE user_id = ?", userId));
        } finally {
            pool.shutdownNow();
            taskIds.forEach(a::release);
            cleanup(taskIds);
        }
    }

    @Test
    @DisplayName("真实 MySQL：重复 release 幂等，不放大许可")
    void realDb_releaseIdempotent_noPermitAmplification() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long first = uniqueTaskId();
        long second = uniqueTaskId();
        long third = uniqueTaskId();
        long fourth = uniqueTaskId();
        TaskDispatchLimiter limiter = limiter(1000, 2, "b10-release");
        try {
            assertTrue(limiter.tryAcquire(first, userId));
            assertTrue(limiter.tryAcquire(second, userId));
            limiter.release(first);
            limiter.release(first);
            limiter.release(999_999_999_999L);

            assertTrue(limiter.tryAcquire(third, userId));
            assertFalse(limiter.tryAcquire(fourth, userId), "重复 release 不得多放出许可");
            assertEquals(2, count("SELECT COUNT(*) FROM task_slots WHERE user_id = ?", userId));
        } finally {
            limiter.release(first);
            limiter.release(second);
            limiter.release(third);
            limiter.release(fourth);
            cleanup(List.of(first, second, third, fourth));
        }
    }

    @Test
    @DisplayName("真实 MySQL：跨实例 stop 释放他实例的槽后，原实例 isHeld=false 且可再申请")
    void realDb_crossInstanceStop_freesSlot() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long runningOnA = uniqueTaskId();
        long queuedOnB = uniqueTaskId();
        TaskDispatchLimiter a = limiter(1000, 1, "b10-stop-a");
        TaskDispatchLimiter b = limiter(1000, 1, "b10-stop-b");
        try {
            assertTrue(a.tryAcquire(runningOnA, userId), "A 实例占住唯一槽");
            assertFalse(b.tryAcquire(queuedOnB, userId), "B 实例应申请不到");
            assertTrue(a.isHeld(runningOnA));

            // 模拟：用户在 B 实例上 stop 了 A 实例持有的任务 -> B 的 markEnded/release 删除槽
            b.release(runningOnA);
            assertFalse(a.isHeld(runningOnA), "A 的 isHeld 必须以 DB 为准，立即变为 false");
            assertTrue(a.tryAcquire(queuedOnB, userId), "跨实例 stop 后槽应可再申请");
        } finally {
            a.release(runningOnA);
            a.release(queuedOnB);
            b.release(queuedOnB);
            cleanup(List.of(runningOnA, queuedOnB));
        }
    }

    // ---------------------- 心跳与回收 ----------------------

    @Test
    @DisplayName("真实 MySQL：heartbeat 刷新后即使原心跳已过 TTL，也不会被回收")
    void realDb_heartbeatRefreshes_preventReclaim() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long taskId = uniqueTaskId();
        TaskDispatchLimiter live = limiter(1000, 100, "b10-hb-live");
        try {
            assertTrue(live.tryAcquire(taskId, userId));
            jdbc.update("UPDATE task_slots SET heartbeat_at = DATE_SUB(NOW(), INTERVAL 10 SECOND)"
                    + " WHERE task_id = ?", taskId);

            live.heartbeatOwnSlots();
            live.reclaimExpiredSlots();

            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId));
            Timestamp heartbeat = jdbc.queryForObject(
                    "SELECT heartbeat_at FROM task_slots WHERE task_id = ?", Timestamp.class, taskId);
            assertNotNull(heartbeat);
            assertTrue(heartbeat.toInstant().isAfter(Instant.now().minusSeconds(5)),
                    "heartbeat 必须被刷新到当前时间");
        } finally {
            live.release(taskId);
            cleanup(List.of(taskId));
        }
    }

    @Test
    @DisplayName("真实 MySQL：心跳过期且无 active run 的槽被回收并写 slot_reclaimed 事件")
    void realDb_expiredHeartbeat_reclaimedWithEvent() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long taskId = uniqueTaskId();
        TaskDispatchLimiter dead = limiter(1000, 100, "b10-dead-instance");
        TaskDispatchLimiter reaper = limiter(1000, 100, "b10-reaper");
        try {
            assertTrue(dead.tryAcquire(taskId, userId));
            jdbc.update("UPDATE task_slots SET heartbeat_at = DATE_SUB(NOW(), INTERVAL 10 SECOND)"
                    + " WHERE task_id = ?", taskId);

            reaper.reclaimExpiredSlots();

            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId),
                    "TTL 过期且无 active run 的孤儿槽必须回收");
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'slot_reclaimed'", taskId),
                    "回收必须留审计事件");
            String payload = string(
                    "SELECT payload FROM task_events WHERE task_id = ? AND event_type = 'slot_reclaimed'"
                            + " ORDER BY id DESC LIMIT 1", taskId);
            assertTrue(payload.contains("heartbeat_ttl_expired"));
            assertTrue(payload.contains("b10-dead-instance"));
            assertTrue(payload.contains("b10-reaper"));
        } finally {
            dead.release(taskId);
            cleanup(List.of(taskId));
        }
    }

    @Test
    @DisplayName("真实 MySQL：TTL 已过但 run 仍 active 时不回收；run 结束后下一轮回收")
    void realDb_staleSlotWithActiveRun_notReclaimedUntilRunEnds() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long userId = uniqueUserId();
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        TaskDispatchLimiter dead = limiter(1000, 100, "b10-dead-active");
        TaskDispatchLimiter reaper = limiter(1000, 100, "b10-reaper-active");
        try {
            assertTrue(dead.tryAcquire(taskId, userId));
            jdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                    + " created_at, updated_at) VALUES (?, ?, 1, 'running', NOW(), NOW(), NOW())",
                    runId, taskId);
            jdbc.update("UPDATE task_slots SET heartbeat_at = DATE_SUB(NOW(), INTERVAL 10 SECOND)"
                    + " WHERE task_id = ?", taskId);

            reaper.reclaimExpiredSlots();
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId),
                    "run 仍 pending/running 时不得回收（防止并发被放大）");
            assertEquals(0, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'slot_reclaimed'", taskId));

            jdbc.update("UPDATE task_runs SET state = 'ended', ended_at = NOW() WHERE run_id = ?", runId);
            reaper.reclaimExpiredSlots();
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId),
                    "run 结束后孤儿槽才允许回收");
            assertEquals(1, count("SELECT COUNT(*) FROM task_events"
                    + " WHERE task_id = ? AND event_type = 'slot_reclaimed'", taskId));
        } finally {
            dead.release(taskId);
            cleanup(List.of(taskId));
        }
    }

    // ---------------------- 启动回填 ----------------------

    @Test
    @DisplayName("真实 MySQL：重建回填幂等，只统计顶层无子任务 active run；团队父任务不占槽")
    void realDb_rebuildFromActiveRuns_idempotentTopLevelOnly() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过回填测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();

        long pendingTask = uniqueTaskId();
        long runningTask = uniqueTaskId();
        long endedTask = uniqueTaskId();
        long childTask = uniqueTaskId();
        // R-10J：团队父任务 + 成员子任务，父 run 只承载心跳，不占并发槽
        long teamParent = uniqueTaskId();
        long teamChild = uniqueTaskId();
        List<Long> taskIds = List.of(pendingTask, runningTask, endedTask, childTask,
                teamParent, teamChild);
        try {
            insertTask(pendingTask, userId, agentId, null);
            insertTask(runningTask, userId, agentId, null);
            insertTask(endedTask, userId, agentId, null);
            insertTask(childTask, userId, agentId, endedTask);
            insertTask(teamParent, userId, agentId, null);
            insertTask(teamChild, userId, agentId, teamParent);
            insertRun(pendingTask, "pending");
            insertRun(runningTask, "running");
            insertRun(endedTask, "ended");
            insertRun(childTask, "running");
            insertRun(teamParent, "running");
            insertRun(teamChild, "pending");

            TaskDispatchLimiter rebuilt = limiter(1000, 100, "b10-rebuild");
            rebuilt.rebuildFromActiveRuns();

            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", pendingTask));
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", runningTask));
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", endedTask));
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", childTask),
                    "子任务 run 不占槽");
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", teamParent),
                    "团队父任务只承载 run 心跳，不得占用并发槽");
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", teamChild),
                    "团队成员 run 不占槽");
            assertTrue(rebuilt.isHeld(pendingTask));
            assertFalse(rebuilt.isHeld(childTask));
            assertFalse(rebuilt.isHeld(teamParent));

            rebuilt.rebuildFromActiveRuns();
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", pendingTask),
                    "重复回填必须幂等");
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", runningTask));
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", teamParent));

            rebuilt.release(pendingTask);
            rebuilt.release(runningTask);
        } finally {
            cleanup(taskIds);
        }
    }

    // ---------------------- 排队扫描 SQL（既有行为） ----------------------

    @Test
    @DisplayName("真实 MySQL：扫描 SQL 仍选中「error + queued」的排队重试；出现 dispatched 后不再选中")
    void realDb_scanSqlSelectsQueuedRetryInError() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过扫描 SQL 测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();

        long taskId = uniqueTaskId();
        try {
            jdbc.update(
                    "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                            + " input_type, command_mode, workspace_path, status, retry_count)"
                            + " VALUES (?, ?, ?, ?, 'p5-v5-scan-check', 'x', 'text', 'goal', '/tmp', 'error', 2)",
                    taskId, "p5-v5-scan-" + taskId, userId, agentId);
            jdbc.update(
                    "INSERT INTO task_events (task_id, event_type, payload, actor)"
                            + " VALUES (?, 'queued', '{\"retry\":true}', 'system')",
                    taskId);

            assertTrue(jdbc.queryForList(TaskDispatchQueueScanner.SCAN_SQL, Long.class).contains(taskId),
                    "error + queued 的排队重试必须被扫描器选中，否则会永久不再补位");
            Map<String, Object> row = jdbc.queryForMap(
                    "SELECT status, retry_count FROM tasks WHERE id = ?", taskId);
            assertEquals("error", row.get("status"));
            assertEquals(2, ((Number) row.get("retry_count")).intValue());

            jdbc.update(
                    "INSERT INTO task_events (task_id, event_type, payload, actor)"
                            + " VALUES (?, 'dispatched', '{}', 'system')",
                    taskId);
            assertFalse(jdbc.queryForList(TaskDispatchQueueScanner.SCAN_SQL, Long.class).contains(taskId),
                    "queued 之后已有 dispatched 的任务不得再被选中");
        } finally {
            cleanup(List.of(taskId));
        }
    }

    // ---------------------- 夹具 ----------------------

    private static TaskDispatchLimiter limiter(int global, int perUser, String instanceId) {
        return new TaskDispatchLimiter(jdbc, global, perUser, instanceId, 2);
    }

    private static void insertTask(long taskId, long userId, long agentId, Long parentTaskId) {
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, parent_task_id)"
                        + " VALUES (?, ?, ?, ?, 'b10-slot-test', 'x', 'text', 'goal', '/tmp', 'created', ?)",
                taskId, "b10-" + taskId, userId, agentId, parentTaskId);
    }

    private static void insertRun(long taskId, String state) {
        jdbc.update(
                "INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                        + " ended_at, created_at, updated_at)"
                        + " VALUES (?, ?, 1, ?, NOW(), ?, NOW(), NOW())",
                UUID.randomUUID().toString(), taskId, state,
                "ended".equals(state) ? new Timestamp(System.currentTimeMillis()) : null);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static String string(String sql, Object... args) {
        return jdbc.queryForObject(sql, String.class, args);
    }

    private static void cleanup(Collection<Long> taskIds) {
        if (taskIds.isEmpty()) {
            return;
        }
        String in = String.join(",", taskIds.stream().map(String::valueOf).toList());
        jdbc.update("DELETE FROM task_events WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_slots WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_runs WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_mandates WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM tasks WHERE id IN (" + in + ")");
    }

    private static final AtomicInteger TASK_ID_SEQ = new AtomicInteger();

    private static long uniqueTaskId() {
        return 9_100_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }

    private static long uniqueUserId() {
        return 9_200_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_033L,
                1_000_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}