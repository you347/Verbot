package com.verbot.schedule.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.schedule.entity.ScheduledTask;
import com.verbot.schedule.mapper.ScheduledTaskMapper;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.service.TaskService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link ScheduleServiceImpl#dispatchDue()} 单元测试（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>重点覆盖「原子认领」：多实例同时扫到同一行时，只有 CAS 命中的那个实例能派发，
 * 其余直接跳过 —— 这是单实例假设被打破后的唯一防线。</p>
 */
@ExtendWith(MockitoExtension.class)
class ScheduleServiceImplTest {

    @Mock
    private ScheduledTaskMapper scheduleMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private TaskService taskService;

    private ScheduleServiceImpl service;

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
        // 记账：last_task_id 与 run_count
        assertEquals(12L, task.getLastTaskId());
        assertEquals(1, task.getRunCount());
        verify(scheduleMapper).updateById(task);
    }

    @Test
    @DisplayName("认领失败（别的实例先抢到）：本次不派发")
    void dispatchDue_claimLost_skipsDispatch() {
        when(scheduleMapper.selectList(any())).thenReturn(List.of(dueTask()));
        when(scheduleMapper.update(isNull(), any())).thenReturn(0);

        assertEquals(0, service.dispatchDue());

        verifyNoInteractions(taskService);
        verify(scheduleMapper, never()).updateById(any(ScheduledTask.class));
    }

    @Test
    @DisplayName("派发失败：不抛出，next_run_at 已推进，不写运行结果")
    void dispatchDue_dispatchFails_swallowsAndSkips() {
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
        verify(scheduleMapper, never()).updateById(any(ScheduledTask.class));
    }
}