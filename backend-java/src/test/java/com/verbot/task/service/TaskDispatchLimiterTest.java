package com.verbot.task.service;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTimeoutPreemptively;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.Mockito.mock;

/**
 * P5/V5 {@link TaskDispatchLimiter} 测试。
 *
 * <p>两层：</p>
 * <ul>
 *   <li>纯信号量语义（Mockito 提供 JdbcTemplate 占位）：全局/单用户上限、release 补位与幂等、
 *       非阻塞；</li>
 *   <li>真实 MySQL（dev 库 3307）：{@link TaskDispatchLimiter#rebuildFromActiveRuns()}
 *       从 {@code task_runs JOIN tasks} 的 active run 计数恢复许可。用临时 task_id，
 *       finally 清理；连不上库时 JUnit Assumption 跳过并如实写「未实测」。</li>
 * </ul>
 */
@ExtendWith(MockitoExtension.class)
class TaskDispatchLimiterTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    private TaskDispatchLimiter limiter;

    @BeforeEach
    void setUp() {
        limiter = new TaskDispatchLimiter(jdbcTemplate, 12, 3);
    }

    @Test
    @DisplayName("10 个任务 / 单用户 3 槽：只有 3 个 acquire 成功，其余 false")
    void perUserLimit_allowsOnlyThree() {
        int success = 0;
        for (long taskId = 1; taskId <= 10; taskId++) {
            if (limiter.tryAcquire(taskId, 100L)) {
                success++;
            }
        }
        assertEquals(3, success, "单用户并发上限必须是 3");
    }

    @Test
    @DisplayName("不同用户可并行，直到全局上限；per-user 失败必须归还全局许可")
    void globalLimitAcrossUsers() {
        TaskDispatchLimiter four = new TaskDispatchLimiter(jdbcTemplate, 4, 3);
        assertTrue(four.tryAcquire(1L, 100L));
        assertTrue(four.tryAcquire(2L, 100L));
        assertTrue(four.tryAcquire(3L, 100L));
        assertFalse(four.tryAcquire(4L, 100L), "单用户已满");
        assertTrue(four.tryAcquire(5L, 200L));
        assertFalse(four.tryAcquire(6L, 201L), "全局 4 个已被占满");
        // 归还一个后，其它用户可补位
        four.release(1L);
        assertTrue(four.tryAcquire(6L, 201L));
    }

    @Test
    @DisplayName("release 后补位；重复 release 幂等，不会多放出许可")
    void releaseFreesSlotAndIsIdempotent() {
        assertTrue(limiter.tryAcquire(1L, 100L));
        assertTrue(limiter.tryAcquire(2L, 100L));
        assertTrue(limiter.tryAcquire(3L, 100L));
        assertFalse(limiter.tryAcquire(4L, 100L));

        limiter.release(1L);
        assertTrue(limiter.tryAcquire(4L, 100L));

        // 重复释放同一个 task：unknown taskId no-op，不得再多放出 1 个许可
        limiter.release(1L);
        limiter.release(999L);
        assertFalse(limiter.tryAcquire(5L, 100L));
    }

    @Test
    @DisplayName("同一 taskId 重复 tryAcquire 视为已持有、不重复占用许可")
    void repeatedAcquireSameTaskDoesNotDoubleCount() {
        assertTrue(limiter.tryAcquire(1L, 100L));
        assertTrue(limiter.tryAcquire(1L, 100L));
        assertTrue(limiter.tryAcquire(2L, 100L));
        assertTrue(limiter.tryAcquire(3L, 100L));
        assertFalse(limiter.tryAcquire(4L, 100L), "重复申请不得提前耗尽许可");
    }

    @Test
    @DisplayName("满槽时 tryAcquire 立即返回 false（不阻塞线程）")
    void tryAcquireNeverBlocks() {
        TaskDispatchLimiter one = new TaskDispatchLimiter(jdbcTemplate, 1, 1);
        assertTrue(one.tryAcquire(1L, 1L));
        AtomicInteger rejected = new AtomicInteger();
        assertTimeoutPreemptively(Duration.ofSeconds(1), () -> {
            for (int i = 0; i < 100; i++) {
                if (!one.tryAcquire(1000L + i, 1L)) {
                    rejected.incrementAndGet();
                }
            }
        });
        assertEquals(100, rejected.get());
    }

    // ---------------------- 真实 MySQL：重启重建 ----------------------

    private static JdbcTemplate realJdbc;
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
            realJdbc = jdbc;
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：rebuildFromActiveRuns 按 task_runs JOIN tasks 的 active 计数恢复许可")
    void realDb_rebuildFromActiveRuns() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);

        // 复用 dev 库已有的 user/agent 以满足 tasks 的外键；没有则跳过
        List<Map<String, Object>> agents = realJdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过重建测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();

        int otherActive = countActiveRuns();
        assumeTrue(otherActive <= 8, "dev 库其它 active run 过多（" + otherActive + "），跳过以保证全局许可断言稳定");
        Integer userActive = realJdbc.queryForObject(
                "SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                        + " WHERE r.state IN ('pending','running') AND t.user_id = ?",
                Integer.class, userId);
        assumeTrue(userActive == null || userActive == 0,
                "该用户已有 active run（" + userActive + "），跳过以保证单用户许可断言稳定");

        long taskA = uniqueTaskId();
        long taskB = uniqueTaskId();
        long taskC = uniqueTaskId();
        long taskD = uniqueTaskId();
        List<Long> taskIds = List.of(taskA, taskB, taskC, taskD);
        try {
            for (long taskId : taskIds) {
                realJdbc.update(
                        "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                                + " input_type, command_mode, workspace_path, status)"
                                + " VALUES (?, ?, ?, ?, 'p5-v5-limiter-test', 'x', 'text', 'goal', '/tmp', 'created')",
                        taskId, "p5-v5-" + taskId, userId, agentId);
            }
            // 两个 active（pending + running）、一个已结束
            realJdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, created_at, updated_at)"
                    + " VALUES (UUID(), ?, 1, 'pending', NOW(), NOW())", taskA);
            realJdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                    + " created_at, updated_at) VALUES (UUID(), ?, 1, 'running', NOW(), NOW(), NOW())", taskB);
            realJdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, ended_at,"
                    + " created_at, updated_at) VALUES (UUID(), ?, 1, 'ended', NOW(), NOW(), NOW())", taskC);

            TaskDispatchLimiter rebuilt = new TaskDispatchLimiter(realJdbc, 12, 3);
            rebuilt.rebuildFromActiveRuns();

            // 重建后该用户只剩 1 个许可（3 - 2 个 active）
            assertTrue(rebuilt.tryAcquire(900_001L, userId), "重建后应剩 1 个许可");
            assertFalse(rebuilt.tryAcquire(900_002L, userId), "第 2 个申请必须失败");

            // active run 的 taskId 已记入已持有表：release 能真正补位
            rebuilt.release(taskA);
            assertTrue(rebuilt.tryAcquire(900_003L, userId), "收口 active run 后应补位");
            // release 幂等：再释放同一 task 不多放许可
            rebuilt.release(taskA);
            assertFalse(rebuilt.tryAcquire(900_004L, userId));
        } finally {
            cleanup(taskIds);
        }
    }

    @Test
    @DisplayName("真实 MySQL：扫描 SQL 仍选中「error + queued」的排队重试；出现 dispatched 后不再选中")
    void realDb_scanSqlSelectsQueuedRetryInError() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);

        List<Map<String, Object>> agents = realJdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过扫描 SQL 测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();

        long taskId = uniqueTaskId();
        try {
            realJdbc.update(
                    "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                            + " input_type, command_mode, workspace_path, status, retry_count)"
                            + " VALUES (?, ?, ?, ?, 'p5-v5-scan-check', 'x', 'text', 'goal', '/tmp', 'error', 2)",
                    taskId, "p5-v5-scan-" + taskId, userId, agentId);
            realJdbc.update(
                    "INSERT INTO task_events (task_id, event_type, payload, actor)"
                            + " VALUES (?, 'queued', '{\"retry\":true}', 'system')",
                    taskId);

            assertTrue(realJdbc.queryForList(TaskDispatchQueueScanner.SCAN_SQL, Long.class).contains(taskId),
                    "error + queued 的排队重试必须被扫描器选中，否则会永久不再补位");
            Map<String, Object> row = realJdbc.queryForMap(
                    "SELECT status, retry_count FROM tasks WHERE id = ?", taskId);
            assertEquals("error", row.get("status"));
            assertEquals(2, ((Number) row.get("retry_count")).intValue());

            // 补位成功后会写 dispatched：此后不得再次选中（防重复派发）
            realJdbc.update(
                    "INSERT INTO task_events (task_id, event_type, payload, actor)"
                            + " VALUES (?, 'dispatched', '{}', 'system')",
                    taskId);
            assertFalse(realJdbc.queryForList(TaskDispatchQueueScanner.SCAN_SQL, Long.class).contains(taskId),
                    "queued 之后已有 dispatched 的任务不得再被选中");
        } finally {
            cleanup(List.of(taskId));
        }
    }

    private static int countActiveRuns() {
        Integer count = realJdbc.queryForObject(
                "SELECT COUNT(*) FROM task_runs WHERE state IN ('pending','running')", Integer.class);
        return count == null ? 0 : count;
    }

    private static final AtomicInteger TASK_ID_SEQ = new AtomicInteger();

    private static long uniqueTaskId() {
        // Windows 上 nanoTime 粒度可能不足，叠加递增序号，避免同一用例内多次调用撞 id
        return 8_000_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }

    private static void cleanup(List<Long> taskIds) {
        List<Long> ids = new ArrayList<>(taskIds);
        if (ids.isEmpty()) {
            return;
        }
        String in = String.join(",", ids.stream().map(String::valueOf).toList());
        realJdbc.update("DELETE FROM task_events WHERE task_id IN (" + in + ")");
        realJdbc.update("DELETE FROM task_runs WHERE task_id IN (" + in + ")");
        realJdbc.update("DELETE FROM tasks WHERE id IN (" + in + ")");
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}
