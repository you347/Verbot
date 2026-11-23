package com.verbot.schedule.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.schedule.entity.ScheduledTask;
import com.verbot.schedule.mapper.ScheduledTaskMapper;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.service.TaskService;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link ScheduleServiceImpl} 单元测试（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖 WB-4 的四条硬约束：多实例 CAS 只有一个实例派发；坏任务失败同样推进
 * next_run_at 不每分钟重试；停机错过多个周期只派发一次并直接推到未来；
 * run-now 与自动派发共用 next_run_at CAS，同一到期点只建一个任务。</p>
 */
@ExtendWith(MockitoExtension.class)
class ScheduleServiceImplTest {

    private static final long OWNER = 1L;

    @Mock
    private ScheduledTaskMapper scheduleMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private TaskService taskService;

    private ScheduleServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, ScheduledTask.class);
    }

    @BeforeEach
    void setUp() {
        service = new ScheduleServiceImpl(scheduleMapper, agentMapper, taskService);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
            stpUtilMock = null;
        }
    }

    private void login() {
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(OWNER);
    }

    private ScheduledTask dueTask() {
        ScheduledTask task = new ScheduledTask();
        task.setId(7L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setName("每日产出汇总");
        task.setInputText("汇总今天的产出");
        task.setCommandMode("goal");
        task.setScheduleKind("daily");
        task.setScheduleHour(9);
        task.setScheduleMinute(0);
        task.setEnabled(true);
        task.setRunCount(0);
        task.setNextRunAt(LocalDateTime.of(2026, 10, 24, 9, 0, 0));
        return task;
    }

    /** 收集所有 update 的 SET 片段，用于断言失败可见三列确实落库。 */
    private List<String> capturedSqlSets(int expectedCalls) {
        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<ScheduledTask>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(scheduleMapper, times(expectedCalls)).update(isNull(), captor.capture());
        return captor.getAllValues().stream()
                .map(w -> ((LambdaUpdateWrapper<ScheduledTask>) w).getSqlSet())
                .toList();
    }

    @Test
    @DisplayName("无到期任务：不认领、不派发")
    void dispatchDue_noDueTasks_doesNothing() {
        when(scheduleMapper.selectList(any())).thenReturn(List.of());

        assertEquals(0, service.dispatchDue());

        verify(scheduleMapper, never()).update(isNull(), any());
        verifyNoInteractions(taskService);
    }

    @Test
    @DisplayName("认领成功：派发一次，记 run_count 与 last_task_id，next_run_at 已在认领时推进")
    void dispatchDue_claimWins_dispatchesOnce() {
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectList(any())).thenReturn(List.of(task));
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(12L);

        assertEquals(1, service.dispatchDue());

        ArgumentCaptor<TaskCreateRequest> requestCaptor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).createAndDispatch(anyLong(), requestCaptor.capture());
        assertEquals("汇总今天的产出", requestCaptor.getValue().getInputText());

        // next_run_at 被认领推进到「下一个 09:00」；具体日期随当天变化，不能写死
        assertTrue(task.getNextRunAt().isAfter(LocalDateTime.of(2026, 10, 24, 9, 0, 0)));
        assertEquals(9, task.getNextRunAt().getHour());
        assertEquals(0, task.getNextRunAt().getMinute());
        // 记账：last_task_id / run_count / 失败可见三列
        assertEquals(12L, task.getLastTaskId());
        assertEquals(1, task.getRunCount());
        assertEquals(ScheduleServiceImpl.STATUS_SUCCEEDED, task.getLastStatus());
        assertNull(task.getLastError(), "成功必须清掉上次失败的错误摘要");
        assertTrue(task.getLastAttemptAt() != null);

        List<String> sets = capturedSqlSets(2);
        assertTrue(sets.get(1).contains("last_status"));
        assertTrue(sets.get(1).contains("last_error"));
        assertTrue(sets.get(1).contains("last_attempt_at"));
    }

    @Test
    @DisplayName("多实例：两个实例同时扫到同一行，只有 CAS 命中者派发（不重复）")
    void dispatchDue_twoInstances_onlyCasWinnerDispatches() {
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectList(any())).thenReturn(List.of(task));
        // 第一次认领命中（实例 A），第二次返回 0（实例 B 已被抢走）
        when(scheduleMapper.update(isNull(), any())).thenReturn(1, 0);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(12L);

        ScheduleServiceImpl instanceA = new ScheduleServiceImpl(scheduleMapper, agentMapper, taskService);
        ScheduleServiceImpl instanceB = new ScheduleServiceImpl(scheduleMapper, agentMapper, taskService);

        assertEquals(1, instanceA.dispatchDue());
        assertEquals(0, instanceB.dispatchDue());

        verify(taskService, times(1)).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }

    @Test
    @DisplayName("认领失败（别的实例先抢到）：本次不派发")
    void dispatchDue_claimLost_skipsDispatch() {
        when(scheduleMapper.selectList(any())).thenReturn(List.of(dueTask()));
        when(scheduleMapper.update(isNull(), any())).thenReturn(0);

        assertEquals(0, service.dispatchDue());

        verifyNoInteractions(taskService);
    }

    @Test
    @DisplayName("派发失败：不抛出，next_run_at 已推进（坏任务不每分钟重试），落 last_status=failed + 错误摘要")
    void dispatchDue_dispatchFails_recordsFailureAndSkips() {
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectList(any())).thenReturn(List.of(task));
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class)))
                .thenThrow(new IllegalStateException("Python 未启动"));

        assertEquals(0, service.dispatchDue());

        // 认领已把 next_run_at 推到下一次（下一个 09:00），坏任务不会每分钟重试
        assertTrue(task.getNextRunAt().isAfter(LocalDateTime.of(2026, 10, 24, 9, 0, 0)));
        assertEquals(9, task.getNextRunAt().getHour());
        assertEquals(0, task.getNextRunAt().getMinute());
        // 失败可见：状态、错误摘要、尝试时间都落到行上
        assertEquals(ScheduleServiceImpl.STATUS_FAILED, task.getLastStatus());
        assertEquals("Python 未启动", task.getLastError());
        assertTrue(task.getLastAttemptAt() != null);
        assertNull(task.getLastTaskId(), "失败不产生新任务，last_task_id 不变");

        List<String> sets = capturedSqlSets(2);
        assertTrue(sets.get(1).contains("last_status"));
        assertTrue(sets.get(1).contains("last_error"));
    }

    @Test
    @DisplayName("失败原因超过 500 字符：截断到 500（列宽）")
    void dispatchDue_failureError_truncatedToColumnWidth() {
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectList(any())).thenReturn(List.of(task));
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class)))
                .thenThrow(new IllegalStateException("x".repeat(800)));

        assertEquals(0, service.dispatchDue());

        assertEquals(ScheduleServiceImpl.MAX_ERROR_CHARS, task.getLastError().length());
    }

    @Test
    @DisplayName("停机错过多个周期：恢复后只派发一次，next_run_at 直接推到未来（不并发补跑）")
    void dispatchDue_missedSeveralPeriods_dispatchesOnceAndSkipsToNext() {
        ScheduledTask task = dueTask();
        // 错过 3 天的每日 09:00 点
        task.setNextRunAt(LocalDateTime.now().withNano(0).minusDays(3).withHour(9).withMinute(0));
        when(scheduleMapper.selectList(any())).thenReturn(List.of(task));
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(12L);

        assertEquals(1, service.dispatchDue());

        // 只推进一次：下一次是未来最近的一个 09:00，而不是把 3 个错过的点逐个补跑
        assertTrue(task.getNextRunAt().isAfter(LocalDateTime.now()));
        assertEquals(9, task.getNextRunAt().getHour());
        assertEquals(1, task.getRunCount());
        verify(taskService, times(1)).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }

    // ------------------------------------------------------------------
    // runNow：与自动派发互斥 / 成功失败都可见
    // ------------------------------------------------------------------

    @Test
    @DisplayName("run-now 到期点与自动派发互斥：自动派发先认领后，run-now 返回 42901 且不建任务")
    void runNow_autoDispatchAlreadyClaimed_isRejectedWithoutDispatch() {
        login();
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectOne(any())).thenReturn(task);
        // 自动派发已在 run-now 读取之后认领（CAS 影响行数 0）
        when(scheduleMapper.update(isNull(), any())).thenReturn(0);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.runNow(7L));

        assertEquals(ResultCode.TOO_MANY_REQUESTS.getCode(), ex.getCode());
        verifyNoInteractions(taskService);
    }

    @Test
    @DisplayName("run-now 先认领：到期点推进后派发一次并记 succeeded")
    void runNow_claimWins_dispatchesOnceAndRecordsSuccess() {
        login();
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectOne(any())).thenReturn(task);
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(33L);

        var item = service.runNow(7L);

        assertEquals(33L, task.getLastTaskId());
        assertEquals(1, task.getRunCount());
        assertEquals(ScheduleServiceImpl.STATUS_SUCCEEDED, task.getLastStatus());
        assertNull(task.getLastError());
        // 到期点被认领推进到未来，自动派发不会再跑同一个点
        assertTrue(task.getNextRunAt().isAfter(LocalDateTime.now()));
        assertEquals(33L, item.lastTaskId());
        assertEquals(ScheduleServiceImpl.STATUS_SUCCEEDED, item.lastStatus());
        verify(taskService, times(1)).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }

    @Test
    @DisplayName("run-now 未到点：不改变计划时间（下次执行不变），照常派发一次")
    void runNow_notDue_keepsNextRunAt() {
        login();
        ScheduledTask task = dueTask();
        LocalDateTime future = LocalDateTime.now().withNano(0).plusDays(1).withHour(9).withMinute(0);
        task.setNextRunAt(future);
        when(scheduleMapper.selectOne(any())).thenReturn(task);
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(34L);

        service.runNow(7L);

        assertEquals(future, task.getNextRunAt());
        assertEquals(34L, task.getLastTaskId());
        assertEquals(ScheduleServiceImpl.STATUS_SUCCEEDED, task.getLastStatus());
        verify(taskService, times(1)).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }

    @Test
    @DisplayName("run-now 派发失败：不抛（保证失败记录不被回滚），last_status=failed + 错误摘要可见")
    void runNow_dispatchFails_recordsFailureWithoutThrowing() {
        login();
        ScheduledTask task = dueTask();
        when(scheduleMapper.selectOne(any())).thenReturn(task);
        when(scheduleMapper.update(isNull(), any())).thenReturn(1);
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class)))
                .thenThrow(new IllegalStateException("Python 未启动"));

        var item = service.runNow(7L);

        assertEquals(ScheduleServiceImpl.STATUS_FAILED, item.lastStatus());
        assertEquals("Python 未启动", item.lastError());
        assertTrue(task.getLastAttemptAt() != null);
        assertTrue(task.getNextRunAt().isAfter(LocalDateTime.of(2026, 10, 24, 9, 0, 0)));
    }

    @Test
    @DisplayName("失败摘要：无消息退化为异常类名；超长截断，不落超列宽内容")
    void truncateError_fallbackAndLimit() {
        assertEquals("IllegalStateException",
                ScheduleServiceImpl.truncateError(new IllegalStateException()));

        String longMessage = ScheduleServiceImpl.truncateError(
                new IllegalStateException("y".repeat(1200)));
        assertEquals(ScheduleServiceImpl.MAX_ERROR_CHARS, longMessage.length());
        assertFalse(longMessage.isEmpty());
    }
}