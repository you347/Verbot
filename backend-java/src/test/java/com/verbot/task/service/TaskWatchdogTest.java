package com.verbot.task.service;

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
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link TaskWatchdog} 单元测试（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖四类分支：无卡死任务、正常标记、扫描与更新之间的竞态、开关关闭；
 * 另加一条 SQL 断言，防止「巡检状态集合」或「心跳口径」被误改回去。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskWatchdogTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private NotificationMapper notificationMapper;

    @Mock
    private TaskWriteTxService taskWriteTxService;

    private TaskWatchdog watchdog;

    @BeforeEach
    void setUp() {
        watchdog = new TaskWatchdog(jdbcTemplate, notificationMapper, taskWriteTxService);
        ReflectionTestUtils.setField(watchdog, "enabled", true);
        ReflectionTestUtils.setField(watchdog, "staleMinutes", 15);
        ReflectionTestUtils.setField(watchdog, "revokedGraceSeconds", 90);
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
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(stuckRow(12L, 1L, 5L, "executing", "每日产出汇总")));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);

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
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(stuckRow(13L, 1L, null, "planning", "计划中的任务")));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(0);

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
    @DisplayName("SQL 契约：巡检 planning/executing/retrying，心跳取 tasks 与 task_steps 的较大值")
    void sweep_sqlCoversActiveStatusesAndHeartbeat() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate, times(2)).queryForList(sqlCaptor.capture(), any(Object[].class));
        String sql = sqlCaptor.getAllValues().stream()
                .filter(s -> s.contains("GREATEST(t.updated_at"))
                .findFirst()
                .orElse("");
        assertTrue(sql.contains("'planning','executing','retrying'"), "巡检状态集合被改动：" + sql);
        assertTrue(sql.contains("MAX(s.updated_at)"), "心跳未取 task_steps：" + sql);
        assertTrue(sql.contains("GREATEST(t.updated_at"), "心跳未与 tasks.updated_at 取较大值：" + sql);
        assertFalse(sql.contains("'created'"), "created 属合法静止状态，不应参与巡检：" + sql);
    }

    @Test
    @DisplayName("阈值下限：stale-minutes 配成 0 或负数时按 1 分钟兜底")
    void sweep_nonPositiveThreshold_fallsBackToOne() {
        ReflectionTestUtils.setField(watchdog, "staleMinutes", 0);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        watchdog.sweep();

        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> argsCaptor = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, times(2)).queryForList(sqlCaptor.capture(), argsCaptor.capture());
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
        verify(jdbcTemplate, times(2)).queryForList(sqlCaptor.capture(), argsCaptor.capture());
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
}