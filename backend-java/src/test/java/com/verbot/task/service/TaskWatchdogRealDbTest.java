package com.verbot.task.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

/**
 * R-10J {@link TaskWatchdog} 真实 MySQL 判定口径测试。
 *
 * <p>Mock 单测只能断言 SQL 文本；这里直接落库验证「团队父任务按 run 心跳判失联」的语义：</p>
 * <ul>
 *   <li>父任务 {@code tasks.updated_at} 陈旧（2h）、成员全部终态、父 run 心跳新鲜
 *       → <b>不</b>判超时（成员完成后做汇总期间保持存活）；</li>
 *   <li>同样的父任务但父 run 心跳也陈旧（Python 进程已挂）→ 仍判超时（不会永不超时）；</li>
 *   <li>没有 run 的任务（普通单 Agent 旧口径）→ 仍按 {@code tasks.updated_at} 收口。</li>
 * </ul>
 *
 * <p>测试库隔离与基线见 {@link RealDbTestSupport}；连不上 verbot_test 时 JUnit Assumption 跳过。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskWatchdogRealDbTest {

    private static final String TITLE_PREFIX = "r10j-watchdog-test";

    private static JdbcTemplate jdbc;

    private static volatile boolean dbAvailable;

    private static String dbUnavailableReason = "";

    @Mock
    private NotificationMapper notificationMapper;

    private final List<Long> createdTaskIds = new ArrayList<>();

    @BeforeAll
    static void initRealMysql() {
        if (!RealDbTestSupport.isAvailable()) {
            dbUnavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            jdbc = RealDbTestSupport.jdbcTemplate();
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterEach
    void cleanup() {
        if (jdbc == null || createdTaskIds.isEmpty()) {
            return;
        }
        String in = String.join(",", createdTaskIds.stream().map(String::valueOf).toList());
        jdbc.update("DELETE FROM notifications WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_steps WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_events WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_runs WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_slots WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM tasks WHERE id IN (" + in + ")");
        createdTaskIds.clear();
    }

    @Test
    @DisplayName("团队父任务有心跳：成员全终态 + tasks.updated_at 陈旧 2h，仍不判超时")
    void teamParentWithFreshRunHeartbeat_notTimedOut() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long parent = insertTask(null, "executing", 120);
        insertTask(parent, "done", 120);
        insertRun(parent, "running", 0);

        watchdog(1).sweep();

        assertEquals("executing", status(parent),
                "父 run 心跳新鲜时不得按 tasks.updated_at 误杀（汇总期间必须存活）");
        verify(notificationMapper, never()).insert(any(Notification.class));
    }

    @Test
    @DisplayName("团队父任务无心跳：成员全终态 + 父 run 心跳陈旧 2h → 仍判超时并通知")
    void teamParentWithoutFreshHeartbeat_stillTimedOut() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long parent = insertTask(null, "executing", 120);
        insertTask(parent, "done", 120);
        insertRun(parent, "running", 120);

        watchdog(1).sweep();

        assertEquals("error", status(parent), "心跳停止（Python 挂掉）必须能收口，不能永不超时");
        String message = jdbc.queryForObject(
                "SELECT error_message FROM tasks WHERE id = ?", String.class, parent);
        assertTrue(message != null && message.contains("超时"), "超时原因需可追溯：" + message);
        verify(notificationMapper, times(1)).insert(any(Notification.class));
    }

    @Test
    @DisplayName("无 run 的普通任务：仍按 tasks.updated_at 判超时（非团队行为不变）")
    void taskWithoutRun_usesTasksUpdatedAt() {
        assumeTrue(dbAvailable, "MySQL/迁移不可用，未实测：" + dbUnavailableReason);
        long taskId = insertTask(null, "executing", 120);

        watchdog(1).sweep();

        assertEquals("error", status(taskId), "普通单 Agent 任务收口口径不得被改动");
    }

    // ---------------------- 夹具 ----------------------

    private TaskWatchdog watchdog(int staleMinutes) {
        TaskWatchdog watchdog = new TaskWatchdog(jdbc, notificationMapper,
                mock(TaskWriteTxService.class), mock(PythonInternalClient.class));
        ReflectionTestUtils.setField(watchdog, "enabled", true);
        ReflectionTestUtils.setField(watchdog, "staleMinutes", staleMinutes);
        ReflectionTestUtils.setField(watchdog, "revokedGraceSeconds", 90);
        ReflectionTestUtils.setField(watchdog, "waitingInputTtlHours", 24);
        return watchdog;
    }

    private long insertTask(Long parentTaskId, String status, int updatedAgeMinutes) {
        long taskId = uniqueTaskId();
        createdTaskIds.add(taskId);
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, parent_task_id,"
                        + " created_at, updated_at)"
                        + " VALUES (?, ?, ?, ?, ?, 'x', 'text', 'goal', '/tmp', ?, ?,"
                        + "   DATE_SUB(NOW(), INTERVAL ? MINUTE), DATE_SUB(NOW(), INTERVAL ? MINUTE))",
                taskId, "r10j-" + taskId, RealDbTestSupport.BASELINE_USER_ID,
                RealDbTestSupport.BASELINE_AGENT_ID, TITLE_PREFIX + "-" + taskId, status,
                parentTaskId, updatedAgeMinutes, updatedAgeMinutes);
        return taskId;
    }

    private void insertRun(long taskId, String state, int heartbeatAgeMinutes) {
        jdbc.update(
                "INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                        + " heartbeat_at, created_at, updated_at)"
                        + " VALUES (?, ?, 1, ?, DATE_SUB(NOW(), INTERVAL 120 MINUTE),"
                        + "   DATE_SUB(NOW(), INTERVAL ? MINUTE),"
                        + "   DATE_SUB(NOW(), INTERVAL 120 MINUTE), NOW())",
                UUID.randomUUID().toString(), taskId, state, heartbeatAgeMinutes);
    }

    private String status(long taskId) {
        return jdbc.queryForObject("SELECT status FROM tasks WHERE id = ?", String.class, taskId);
    }

    private static final AtomicInteger TASK_ID_SEQ = new AtomicInteger();

    private static long uniqueTaskId() {
        return 9_300_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }
}
