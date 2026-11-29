package com.verbot.task.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.TaskStopPayload;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link TaskWatchdog} 单元测试（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖四类分支：无卡死任务、正常标记、扫描与更新之间的竞态、开关关闭；
 * 另加 SQL 断言，防止「巡检状态集合」或「心跳口径」被误改回去。
 * R-10J2 起补充 waiting_input TTL 主判定（超时取消 / Python 失败仍取消 / 未超时不动 /
 * CAS 竞争不重复通知）。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskWatchdogTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private NotificationMapper notificationMapper;

    @Mock
    private TaskWriteTxService taskWriteTxService;

    @Mock
    private PythonInternalClient pythonInternalClient;

    private TaskWatchdog watchdog;

    @BeforeEach
    void setUp() {
        watchdog = new TaskWatchdog(jdbcTemplate, notificationMapper, taskWriteTxService,
                pythonInternalClient);
        ReflectionTestUtils.setField(watchdog, "enabled", true);
        ReflectionTestUtils.setField(watchdog, "staleMinutes", 15);
        ReflectionTestUtils.setField(watchdog, "revokedGraceSeconds", 90);
        ReflectionTestUtils.setField(watchdog, "waitingInputTtlHours", 24);
    }

    private Map<String, Object> stuckRow(long id, long userId, Long agentId, String status, String title) {
        Map<String, Object> row = new HashMap<>();
        row.put("id", id);
        row.put("user_id", userId);
        row.put("agent_id", agentId);
        row.put("status", status);
        row.put("title", title);
        row.put("last_seen", "2026-10-24T12:00:00");
        return row;
    }

    private Map<String, Object> waitingRow(long id, long userId, Long agentId, String title) {
        Map<String, Object> row = new HashMap<>();
        row.put("id", id);
        row.put("user_id", userId);
        row.put("agent_id", agentId);
        row.put("title", title);
        return row;
    }

    @Test
    @DisplayName("无卡死任务：不更新、不写通知")
    void sweep_noStuckTasks_doesNothing() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
        verifyNoInteractions(notificationMapper);
    }

    @Test
    @DisplayName("卡死任务：置 error + 写一条通知，且通知内容可追溯")
    void sweep_staleTask_marksErrorAndNotifies() {
        when(jdbcTemplate.queryForList(contains("GREATEST(t.updated_at"), any(Object[].class)))
                .thenReturn(List.of(stuckRow(12L, 1L, 5L, "executing", "每日产出汇总")));
        when(jdbcTemplate.update(contains("status = 'error'"), any(Object[].class))).thenReturn(1);

        watchdog.sweep();

        ArgumentCaptor<Object[]> updateArgs = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate).update(anyString(), updateArgs.capture());
        Object[] args = updateArgs.getValue();
        assertTrue(String.valueOf(args[0]).contains("15 分钟没有任何进度更新"));
        assertEquals(12L, args[1]);

        ArgumentCaptor<Notification> captor = ArgumentCaptor.forClass(Notification.class);
        verify(notificationMapper, times(1)).insert(captor.capture());
        Notification notification = captor.getValue();
        assertEquals(1L, notification.getUserId());
        assertEquals(5L, notification.getAgentId());
        assertEquals(12L, notification.getTaskId());
        assertEquals("agent_error", notification.getType());
        assertEquals("任务执行超时：每日产出汇总", notification.getTitle());
        assertFalse(notification.getIsRead());
    }

    @Test
    @DisplayName("竞态：扫描到更新之间任务已结束（影响行数 0）→ 不写通知")
    void sweep_taskFinishedBetweenScanAndUpdate_skipsNotify() {
        when(jdbcTemplate.queryForList(contains("GREATEST(t.updated_at"), any(Object[].class)))
                .thenReturn(List.of(stuckRow(13L, 1L, null, "planning", "计划中的任务")));
        when(jdbcTemplate.update(contains("status = 'error'"), any(Object[].class))).thenReturn(0);

        watchdog.sweep();

        verify(jdbcTemplate).update(anyString(), any(Object[].class));
        verifyNoInteractions(notificationMapper);
    }

    @Test
    @DisplayName("开关关闭：完全不触碰数据库")
    void sweep_disabled_skipsDatabase() {
        ReflectionTestUtils.setField(watchdog, "enabled", false);

        watchdog.sweep();

        verifyNoInteractions(jdbcTemplate);
        verifyNoInteractions(notificationMapper);
    }

    @Test
    @DisplayName("扫描失败：吞掉异常，不影响后续调度")
    void sweep_queryFails_isSwallowed() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenThrow(new IllegalStateException("db down"));

        watchdog.sweep();

        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
        verifyNoInteractions(notificationMapper);
    }

    @Test
    @DisplayName("SQL 契约：巡检 planning/executing/retrying，心跳取 tasks/task_steps/active run 三者最大值")
    void sweep_sqlCoversActiveStatusesAndHeartbeat() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate, times(3)).queryForList(sqlCaptor.capture(), any(Object[].class));
        String sql = sqlCaptor.getAllValues().stream()
                .filter(s -> s.contains("GREATEST(t.updated_at"))
                .findFirst()
                .orElse("");
        assertTrue(sql.contains("'planning','executing','retrying'"), "巡检状态集合被改动：" + sql);
        assertTrue(sql.contains("MAX(s.updated_at)"), "心跳未取 task_steps：" + sql);
        assertTrue(sql.contains("GREATEST(t.updated_at"), "心跳未与 tasks.updated_at 取较大值：" + sql);
        // R-10J：团队父任务没有 task_steps，必须按 active run 心跳判，而不是只看 tasks.updated_at
        assertTrue(sql.contains("MAX(r.heartbeat_at)"), "心跳未取 task_runs.heartbeat_at：" + sql);
        assertTrue(sql.contains("r.state IN ('pending','running')"),
                "run 心跳必须只认 active run（已收口 run 的迟到心跳不代表仍存活）：" + sql);
        assertTrue(sql.contains("EXISTS (SELECT 1 FROM tasks c"),
                "run 心跳只应有子任务的父任务生效（普通单 Agent 口径不变）：" + sql);
        assertFalse(sql.contains("'created'"), "created 属合法静止状态，不应参与巡检：" + sql);
    }

    @Test
    @DisplayName("R-10 团队父任务豁免：存在未终态子任务时 SQL 不选中该父任务")
    void sweep_sqlExemptsTeamParentsWithActiveChildren() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate, times(3)).queryForList(sqlCaptor.capture(), any(Object[].class));
        String sql = sqlCaptor.getAllValues().stream()
                .filter(s -> s.contains("GREATEST(t.updated_at"))
                .findFirst()
                .orElse("");
        // 父任务存在 parent_task_id 指向它、未软删且未终态的子任务 → 豁免 15min 判定
        assertTrue(sql.contains("NOT EXISTS (SELECT 1 FROM tasks c"), "缺少团队父任务豁免：" + sql);
        assertTrue(sql.contains("c.parent_task_id = t.id"), "豁免未按父子关系关联：" + sql);
        assertTrue(sql.contains("c.is_deleted = 0"), "豁免未排除已删除子任务：" + sql);
        assertTrue(sql.contains("c.status NOT IN ('done','error','cancelled')"),
                "子任务 active 口径应为「非终态」（含排队 created / 等待 waiting_input）：" + sql);
    }

    @Test
    @DisplayName("R-10 团队父任务豁免：普通（无子任务）卡死任务仍按 15min 收口")
    void sweep_nonTeamStaleTaskStillKilled() {
        when(jdbcTemplate.queryForList(contains("GREATEST(t.updated_at"), any(Object[].class)))
                .thenReturn(List.of(stuckRow(41L, 1L, null, "executing", "普通卡死任务")));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);

        watchdog.sweep();

        verify(jdbcTemplate).update(anyString(), any(Object[].class));
        verify(notificationMapper, times(1)).insert(any(Notification.class));
    }

    @Test
    @DisplayName("阈值下限：stale-minutes 配成 0 或负数时按 1 分钟兜底")
    void sweep_nonPositiveThreshold_fallsBackToOne() {
        ReflectionTestUtils.setField(watchdog, "staleMinutes", 0);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> argsCaptor = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, times(3)).queryForList(sqlCaptor.capture(), argsCaptor.capture());
        for (int i = 0; i < sqlCaptor.getAllValues().size(); i++) {
            if (sqlCaptor.getAllValues().get(i).contains("GREATEST(t.updated_at")) {
                assertEquals(1, argsCaptor.getAllValues().get(i)[0],
                        "超时阈值应按 1 分钟兜底");
            }
        }
    }

    @Test
    @DisplayName("撤销收敛 SQL：只扫 Mandate 已撤销的任务，含 waiting_input 且按撤销宽限过滤")
    void sweepRevoked_sqlOnlyScansRevokedMandates() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> argsCaptor = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, times(3)).queryForList(sqlCaptor.capture(), argsCaptor.capture());
        int index = -1;
        for (int i = 0; i < sqlCaptor.getAllValues().size(); i++) {
            if (sqlCaptor.getAllValues().get(i).contains("task_mandates")) {
                index = i;
            }
        }
        assertTrue(index >= 0, "缺少撤销收敛扫描：" + sqlCaptor.getAllValues());
        String sql = sqlCaptor.getAllValues().get(index);
        assertTrue(sql.contains("m.revoked_at IS NOT NULL"), "未按撤销标记过滤：" + sql);
        assertTrue(sql.contains("'waiting_input'"), "撤销后 waiting_input 未纳入收敛：" + sql);
        assertTrue(sql.contains("DATE_SUB(NOW(), INTERVAL ? SECOND)"), "缺少撤销宽限：" + sql);
        assertEquals(90, argsCaptor.getAllValues().get(index)[0]);
    }

    @Test
    @DisplayName("撤销收敛：超宽限任务交给 TaskWriteTxService 收敛，正常任务不受影响")
    void sweepRevoked_convergesExpiredRevokedTask() {
        Map<String, Object> revokedRow = new HashMap<>();
        revokedRow.put("id", 21L);
        revokedRow.put("user_id", 1L);
        revokedRow.put("status", "waiting_input");
        when(jdbcTemplate.queryForList(contains("task_mandates"), any(Object[].class)))
                .thenReturn(List.of(revokedRow));
        when(taskWriteTxService.convergeRevokedTask(21L, 1L, TaskMandateService.REVOKED_MESSAGE))
                .thenReturn(true);

        watchdog.sweep();

        verify(taskWriteTxService).convergeRevokedTask(21L, 1L, "授权已撤销");
    }

    @Test
    @DisplayName("撤销收敛：单条失败只跳过该条，后续任务继续收敛")
    void sweepRevoked_singleFailureContinues() {
        Map<String, Object> first = new HashMap<>();
        first.put("id", 31L);
        first.put("user_id", 1L);
        first.put("status", "executing");
        Map<String, Object> second = new HashMap<>();
        second.put("id", 32L);
        second.put("user_id", 1L);
        second.put("status", "planning");
        when(jdbcTemplate.queryForList(contains("task_mandates"), any(Object[].class)))
                .thenReturn(List.of(first, second));
        when(taskWriteTxService.convergeRevokedTask(31L, 1L, TaskMandateService.REVOKED_MESSAGE))
                .thenThrow(new IllegalStateException("db down"));

        watchdog.sweep();

        verify(taskWriteTxService).convergeRevokedTask(32L, 1L, TaskMandateService.REVOKED_MESSAGE);
    }

    // ---------------------- R-10J2：waiting_input TTL 主判定 ----------------------

    @Test
    @DisplayName("waiting_input 超时：先调 Python stop，再 CAS 取消 + error_message + 一条通知")
    void sweepWaitingInputTtl_expired_stopsPythonThenCancelsAndNotifies() {
        when(jdbcTemplate.queryForList(contains("t.status = 'waiting_input'"), any(Object[].class)))
                .thenReturn(List.of(waitingRow(51L, 7L, 3L, "等待确认的计划")));
        when(jdbcTemplate.update(contains("status = 'cancelled'"), any(Object[].class))).thenReturn(1);

        watchdog.sweep();

        ArgumentCaptor<TaskStopPayload> payloadCaptor = ArgumentCaptor.forClass(TaskStopPayload.class);
        verify(pythonInternalClient).stopTask(eq(51L), payloadCaptor.capture());
        assertEquals(7L, payloadCaptor.getValue().getUserId(),
                "Python stop 需携带任务所属用户");

        ArgumentCaptor<Object[]> updateArgs = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate).update(contains("status = 'cancelled'"), updateArgs.capture());
        Object[] args = updateArgs.getValue();
        assertEquals(TaskWatchdog.WAITING_INPUT_TTL_EXPIRED, args[0]);
        assertEquals(51L, args[1]);
        assertEquals(24, args[2], "CAS 需复用同一 TTL 阈值");

        ArgumentCaptor<Notification> captor = ArgumentCaptor.forClass(Notification.class);
        verify(notificationMapper, times(1)).insert(captor.capture());
        Notification notification = captor.getValue();
        assertEquals(7L, notification.getUserId());
        assertEquals(3L, notification.getAgentId());
        assertEquals(51L, notification.getTaskId());
        assertEquals("agent_error", notification.getType());
        assertEquals("任务等待输入超时已取消：等待确认的计划", notification.getTitle());
        assertTrue(notification.getContent().contains("24 小时"));
        assertFalse(notification.getIsRead());
    }

    @Test
    @DisplayName("waiting_input 超时：Python 404/不可用仍按已无上下文取消并通知")
    void sweepWaitingInputTtl_pythonStopFails_stillCancels() {
        when(jdbcTemplate.queryForList(contains("t.status = 'waiting_input'"), any(Object[].class)))
                .thenReturn(List.of(waitingRow(52L, 8L, null, "等待澄清")));
        doThrow(new IllegalStateException("python 404 / unavailable"))
                .when(pythonInternalClient).stopTask(anyLong(), any(TaskStopPayload.class));
        when(jdbcTemplate.update(contains("status = 'cancelled'"), any(Object[].class))).thenReturn(1);

        watchdog.sweep();

        verify(jdbcTemplate).update(contains("status = 'cancelled'"), any(Object[].class));
        verify(notificationMapper, times(1)).insert(any(Notification.class));
    }

    @Test
    @DisplayName("waiting_input 未超时：不调 Python、不更新、不通知")
    void sweepWaitingInputTtl_notExpired_doesNothing() {
        when(jdbcTemplate.queryForList(contains("t.status = 'waiting_input'"), any(Object[].class)))
                .thenReturn(List.of());

        watchdog.sweep();

        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
        verifyNoInteractions(pythonInternalClient);
        verifyNoInteractions(notificationMapper);
    }

    @Test
    @DisplayName("waiting_input TTL SQL：按 status/updated_at/is_deleted 过滤，阈值可配（小时）")
    void sweepWaitingInputTtl_sqlUsesConfiguredHoursAndUpdatedAt() {
        ReflectionTestUtils.setField(watchdog, "waitingInputTtlHours", 2);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> argsCaptor = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, times(3)).queryForList(sqlCaptor.capture(), argsCaptor.capture());
        int index = -1;
        for (int i = 0; i < sqlCaptor.getAllValues().size(); i++) {
            if (sqlCaptor.getAllValues().get(i).contains("t.status = 'waiting_input'")) {
                index = i;
            }
        }
        assertTrue(index >= 0, "缺少 waiting_input TTL 扫描：" + sqlCaptor.getAllValues());
        String sql = sqlCaptor.getAllValues().get(index);
        assertTrue(sql.contains("t.updated_at < DATE_SUB(NOW(), INTERVAL ? HOUR)"),
                "TTL 必须以 tasks.updated_at 为口径（小时）：" + sql);
        assertTrue(sql.contains("t.is_deleted = 0"), "TTL 扫描未排除软删任务：" + sql);
        assertEquals(2, argsCaptor.getAllValues().get(index)[0], "TTL 阈值应可配");
    }

    @Test
    @DisplayName("waiting_input TTL 阈值下限：配成 0/负数按 1 小时兜底")
    void sweepWaitingInputTtl_nonPositiveHours_fallsBackToOne() {
        ReflectionTestUtils.setField(watchdog, "waitingInputTtlHours", 0);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> argsCaptor = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, times(3)).queryForList(sqlCaptor.capture(), argsCaptor.capture());
        for (int i = 0; i < sqlCaptor.getAllValues().size(); i++) {
            if (sqlCaptor.getAllValues().get(i).contains("t.status = 'waiting_input'")) {
                assertEquals(1, argsCaptor.getAllValues().get(i)[0],
                        "TTL 阈值应按 1 小时兜底");
            }
        }
    }

    @Test
    @DisplayName("waiting_input CAS 竞争（影响行数 0）：不重复通知")
    void sweepWaitingInputTtl_casRace_skipsDuplicateNotify() {
        when(jdbcTemplate.queryForList(contains("t.status = 'waiting_input'"), any(Object[].class)))
                .thenReturn(List.of(waitingRow(53L, 9L, 4L, "并发回复的任务")));
        when(jdbcTemplate.update(contains("status = 'cancelled'"), any(Object[].class))).thenReturn(0);

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).update(sqlCaptor.capture(), any(Object[].class));
        String sql = sqlCaptor.getValue();
        assertTrue(sql.contains("status = 'waiting_input'"), "CAS 未校验原状态：" + sql);
        assertTrue(sql.contains("updated_at < DATE_SUB(NOW(), INTERVAL ? HOUR)"),
                "CAS 未复用超时条件：" + sql);
        verify(notificationMapper, never()).insert(any(Notification.class));
    }
}