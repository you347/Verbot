package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.util.AesUtils;
import com.verbot.harness.service.HarnessJobService;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.user.mapper.UserSettingMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-07 stop 确认语义单测：requested / confirmed / error 三字段按真实结果写入。
 *
 * <p>钉住：</p>
 * <ul>
 *   <li>进入 stop 先写 {@code stop_requested_at}；</li>
 *   <li>Python 成功返回才写 {@code stop_confirmed_at}；</li>
 *   <li>Python 异常只写 {@code stop_error}，不写 confirmed（不伪造成功），
 *       本地状态仍按既有 best-effort 收口为 cancelled。</li>
 * </ul>
 */
@ExtendWith(MockitoExtension.class)
class TaskStopConfirmationTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private UserSettingMapper userSettingMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private TaskDispatchLimiter taskDispatchLimiter;
    @Mock
    private TaskStageService taskStageService;
    @Mock
    private HarnessJobService harnessJobService;

    private TaskServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    @BeforeEach
    void setUp() {
        TaskWriteTxService writeTx = new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                taskDispatchLimiter, jdbcTemplate);
        service = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper,
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService,
                taskDispatchLimiter, taskStageService, writeTx, WorkspacePathGuard.defaults());
        ReflectionTestUtils.setField(service, "harnessJobService", harnessJobService);
        lenient().when(taskMapper.update(isNull(), any())).thenReturn(1);
        // 默认视为 Job 已确认；各用例按需覆盖
        lenient().when(harnessJobService.awaitRunTerminal(anyString())).thenReturn(true);
    }

    private Task executingTask() {
        Task task = new Task();
        task.setId(50L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setStatus("executing");
        task.setIsDeleted(0);
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    @Test
    @DisplayName("stop 成功：先写 requested，Python 确认后才写 confirmed，error 为 null")
    void stop_success_writesRequestedAndConfirmed() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());

        TaskStopData data = service.stop(1L, 50L);

        assertEquals("cancelled", data.getStatus());
        assertNotNull(data.getStopRequestedAt(), "请求时间必须写入");
        assertNotNull(data.getStopConfirmedAt(), "Python 成功返回后必须写确认时间");
        assertNull(data.getStopError(), "成功路径不得写 stop_error");
        assertNull(data.getHumanMessage(), "成功路径 human_message 也必须为空");
        assertNotNull(data.getMessage());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<LambdaUpdateWrapper<Task>> captor = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(taskMapper, org.mockito.Mockito.times(2)).update(isNull(), captor.capture());
        List<LambdaUpdateWrapper<Task>> updates = captor.getAllValues();
        assertTrue(updates.get(0).getSqlSet().contains("stop_requested_at"),
                "第一次写入必须是 stop_requested_at：" + updates.get(0).getSqlSet());
        assertFalse(updates.get(0).getSqlSet().contains("stop_confirmed_at"),
                "请求阶段不得提前写确认时间");
        assertTrue(updates.get(1).getSqlSet().contains("stop_confirmed_at"),
                "确认阶段必须写 stop_confirmed_at：" + updates.get(1).getSqlSet());
        assertFalse(updates.get(1).getSqlSet().contains("stop_error"),
                "成功路径不得写 stop_error：" + updates.get(1).getSqlSet());
        assertTrue(updates.get(1).getParamNameValuePairs().containsValue("cancelled"));
    }

    @Test
    @DisplayName("stop 失败：只写 requested + stop_error，不写 confirmed（不伪造成功），状态仍收口 cancelled")
    void stop_pythonFailure_writesErrorNotConfirmed() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        doThrow(new RuntimeException("python down")).when(pythonInternalClient).stopTask(eq(50L), any());

        TaskStopData data = service.stop(1L, 50L);

        assertEquals("cancelled", data.getStatus());
        assertNotNull(data.getStopRequestedAt());
        assertNull(data.getStopConfirmedAt(), "调用失败不得写确认时间");
        assertEquals("python down", data.getStopError());
        assertEquals("停止请求未获确认：python down", data.getHumanMessage(),
                "Python 失败时 human_message 必须解释机器码");

        @SuppressWarnings("unchecked")
        ArgumentCaptor<LambdaUpdateWrapper<Task>> captor = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(taskMapper, org.mockito.Mockito.times(2)).update(isNull(), captor.capture());
        List<LambdaUpdateWrapper<Task>> updates = captor.getAllValues();
        assertTrue(updates.get(0).getSqlSet().contains("stop_requested_at"));
        assertTrue(updates.get(1).getSqlSet().contains("stop_error"),
                "失败阶段必须写 stop_error：" + updates.get(1).getSqlSet());
        assertFalse(updates.get(1).getSqlSet().contains("stop_confirmed_at"),
                "失败阶段不得写 stop_confirmed_at：" + updates.get(1).getSqlSet());
    }

    @Test
    @DisplayName("stop 失败：异常信息超过 255 字按列宽截断，不截断状态语义")
    void stop_pythonFailure_truncatesErrorToColumnWidth() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        doThrow(new RuntimeException("x".repeat(400))).when(pythonInternalClient).stopTask(eq(50L), any());

        TaskStopData data = service.stop(1L, 50L);

        assertEquals(255, data.getStopError().length());
        assertEquals("cancelled", data.getStatus());
    }

    @Test
    @DisplayName("stop 终态任务：守卫前置，不调 Python、不写任何行")
    void stop_terminal_rejectedWithoutWrites() {
        Task done = executingTask();
        done.setStatus("done");
        when(taskMapper.selectOne(any())).thenReturn(done);

        com.verbot.common.exception.BusinessException ex =
                org.junit.jupiter.api.Assertions.assertThrows(
                        com.verbot.common.exception.BusinessException.class,
                        () -> service.stop(1L, 50L));

        assertEquals(com.verbot.common.api.ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).stopTask(anyLong(), any());
        verify(taskMapper, never()).update(any(), any());
    }

    @Test
    @DisplayName("stop CAS 竞争失败：不重复收口 run、不写 succeeded 语义")
    void stop_casFailure_doesNotCloseRun() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskMapper.update(isNull(), any())).thenReturn(0);

        com.verbot.common.exception.BusinessException ex =
                org.junit.jupiter.api.Assertions.assertThrows(
                        com.verbot.common.exception.BusinessException.class,
                        () -> service.stop(1L, 50L));

        assertEquals(com.verbot.common.api.ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskRunService, never()).markEnded(any(), any(), any(), any());
    }

    @Test
    @DisplayName("H3B-J：run 有非终态 Job（等待 false）→ 写 harness_jobs_not_confirmed，Task 仍收口")
    void stop_harnessJobsNotConfirmed_writesStopError() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(50L)).thenReturn(activeRun("run-jobs-pending"));
        when(harnessJobService.awaitRunTerminal("run-jobs-pending")).thenReturn(false);

        TaskStopData data = service.stop(1L, 50L);

        assertEquals("cancelled", data.getStatus(), "等待失败不得改变 Task 收口");
        assertNotNull(data.getStopConfirmedAt(), "Python 已确认，confirmed 不受 Job 观测影响");
        assertEquals("harness_jobs_not_confirmed", data.getStopError());
        assertEquals("后台任务尚未确认停止，请稍后重试或查看任务详情",
                data.getHumanMessage());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<LambdaUpdateWrapper<Task>> captor = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(taskMapper, org.mockito.Mockito.times(2)).update(isNull(), captor.capture());
        assertTrue(captor.getAllValues().get(1).getSqlSet().contains("stop_error"),
                "未确认必须落库 stop_error");
    }

    @Test
    @DisplayName("H3B-J：Job 等待异常 → 按未确认写 stop_error，不阻断 stop")
    void stop_harnessAwaitThrows_writesStopError() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(50L)).thenReturn(activeRun("run-jobs-error"));
        when(harnessJobService.awaitRunTerminal("run-jobs-error"))
                .thenThrow(new RuntimeException("db down"));

        TaskStopData data = service.stop(1L, 50L);

        assertEquals("cancelled", data.getStatus());
        assertEquals("harness_jobs_not_confirmed", data.getStopError());
        assertEquals("后台任务尚未确认停止，请稍后重试或查看任务详情",
                data.getHumanMessage());
    }

    @Test
    @DisplayName("H3B-J：Python 失败 + Job 未确认 → stop_error 合并保留两段信息")
    void stop_pythonFailureAndJobsUnconfirmed_mergesErrors() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(50L)).thenReturn(activeRun("run-jobs-both"));
        when(harnessJobService.awaitRunTerminal("run-jobs-both")).thenReturn(false);
        doThrow(new RuntimeException("python down")).when(pythonInternalClient).stopTask(eq(50L), any());

        TaskStopData data = service.stop(1L, 50L);

        assertEquals("cancelled", data.getStatus());
        assertEquals("python down; harness_jobs_not_confirmed", data.getStopError());
        assertNull(data.getStopConfirmedAt());
    }

    @Test
    @DisplayName("H3B-J：Job 全部终态（等待 true）→ 不写 stop_error")
    void stop_harnessJobsConfirmed_noStopError() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(50L)).thenReturn(activeRun("run-jobs-done"));

        TaskStopData data = service.stop(1L, 50L);

        assertEquals("cancelled", data.getStatus());
        assertNull(data.getStopError());
        verify(harnessJobService).cancelByRun("run-jobs-done");
        verify(harnessJobService).awaitRunTerminal("run-jobs-done");
    }

    private static TaskRun activeRun(String runId) {
        TaskRun run = new TaskRun();
        run.setRunId(runId);
        run.setTaskId(50L);
        return run;
    }
}