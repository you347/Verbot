package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.util.AesUtils;
import com.verbot.event.service.EventStore;
import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.mapper.HarnessJobMapper;
import com.verbot.harness.metrics.HarnessMetrics;
import com.verbot.harness.service.HarnessJobService;
import com.verbot.harness.service.HarnessSpool;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.user.mapper.UserSettingMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.Collections;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.atLeastOnce;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * H1-01 stop 最终确认语义边界：真实 {@link HarnessJobService} 注入 {@link TaskServiceImpl}，
 * 钉住三类高风险边界（不用 mock 顶替 harness 判定，避免「mock 自证」）。
 *
 * <ul>
 *   <li>{@code stop-wait-seconds=0}：明确不等待时，存在非终态 Job 必须判「未确认」，
 *       只写 {@code stop_error}，绝不伪造 Job 已结束；</li>
 *   <li>{@code stop-wait-seconds=0} 且 run 已无 Job：不得凭空写 {@code stop_error}；</li>
 *   <li>等待线程被中断：按未确认处理（保留中断标志），Task 仍 best-effort 收口。</li>
 * </ul>
 *
 * <p>「unknown 不是终态」由 {@code HarnessJobRealDbTest#awaitRunTerminal} 在真实库上钉住
 * （{@code countNonTerminalByRun} 的 {@code state NOT IN (...)} 口径），本类不重复模拟 SQL。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskStopHarnessAwaitTest {

    private static final long USER_ID = 1L;

    private static final long TASK_ID = 50L;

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
    private HarnessJobMapper harnessJobMapper;
    @Mock
    private EventStore eventStore;
    @Mock
    private HarnessSpool harnessSpool;

    private HarnessProperties harnessProperties;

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
                pythonInternalClient, aesUtils, agentConfigAssembler, new ObjectMapper(),
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService,
                taskDispatchLimiter, taskStageService, writeTx, WorkspacePathGuard.defaults());

        harnessProperties = new HarnessProperties();
        // H2-02 起 HarnessJobService 需要 HarnessMetrics（合流后构造参数 +1）
        harnessJobService = new HarnessJobService(harnessJobMapper, eventStore, harnessProperties,
                harnessSpool, new ObjectMapper(),
                new HarnessMetrics(new SimpleMeterRegistry(), harnessProperties));
        // 真实实例注入：stop 的「Job 是否确认」判定必须由 harness 自己给出，而非测试桩
        ReflectionTestUtils.setField(service, "harnessJobService", harnessJobService);

        lenient().when(taskMapper.update(isNull(), any())).thenReturn(1);
        // 级联取消：默认该 run 下无待取消 Job，避免进入事件写入路径
        lenient().when(harnessJobMapper.selectCancelableJobIdsByRun(anyString()))
                .thenReturn(Collections.emptyList());
    }

    @AfterEach
    void clearInterruptFlag() {
        // 中断用例会保留中断标志，必须清理，避免污染后续用例
        Thread.interrupted();
    }

    @Test
    @DisplayName("H1-01：stop-wait-seconds=0 且 run 仍有非终态 Job → 不伪造确认，写 harness_jobs_not_confirmed")
    void zeroWait_nonTerminalJob_isNotConfirmed() {
        harnessProperties.getJobs().setStopWaitSeconds(0);
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(TASK_ID)).thenReturn(activeRun("run-zero-wait"));
        when(harnessJobMapper.countNonTerminalByRun("run-zero-wait")).thenReturn(1L);

        TaskStopData data = service.stop(USER_ID, TASK_ID);

        assertEquals("cancelled", data.getStatus(), "等待失败不得改变 Task 收口");
        assertNotNull(data.getStopConfirmedAt(), "Python 已确认，Task 级 confirmed 不受 Job 观测影响");
        assertEquals("harness_jobs_not_confirmed", data.getStopError(),
                "Job 未确认必须落 stop_error，不得静默当成已停止");
        assertEquals("后台任务尚未确认停止，请稍后重试或查看任务详情",
                data.getHumanMessage(), "human_message 必须给出可读解释");
        // 0 = 明确不等待：只做一次判定，不做轮询
        verify(harnessJobMapper).countNonTerminalByRun("run-zero-wait");
    }

    @Test
    @DisplayName("H1-01：stop-wait-seconds=0 且 run 已无 Job → 不凭空写 stop_error")
    void zeroWait_noJob_noStopError() {
        harnessProperties.getJobs().setStopWaitSeconds(0);
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(TASK_ID)).thenReturn(activeRun("run-zero-empty"));
        when(harnessJobMapper.countNonTerminalByRun("run-zero-empty")).thenReturn(0L);

        TaskStopData data = service.stop(USER_ID, TASK_ID);

        assertEquals("cancelled", data.getStatus());
        assertNull(data.getStopError(), "无 Job 时必须判定为已确认，不写 stop_error");
        assertNull(data.getHumanMessage(), "无 stop_error 时 human_message 也必须为空");
        verify(harnessJobMapper).countNonTerminalByRun("run-zero-empty");
    }

    @Test
    @DisplayName("H1-01：等待线程被中断 → 按未确认处理，保留中断标志，Task 仍收口")
    void interruptedWait_treatedAsUnconfirmed() {
        harnessProperties.getJobs().setStopWaitSeconds(5);
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(TASK_ID)).thenReturn(activeRun("run-interrupted"));
        when(harnessJobMapper.countNonTerminalByRun("run-interrupted")).thenReturn(1L);

        Thread.currentThread().interrupt();
        TaskStopData data = service.stop(USER_ID, TASK_ID);

        assertEquals("cancelled", data.getStatus(), "中断只影响 Job 确认，不回滚 Task 收口");
        assertEquals("harness_jobs_not_confirmed", data.getStopError());
        assertEquals("后台任务尚未确认停止，请稍后重试或查看任务详情",
                data.getHumanMessage());
        assertTrue(Thread.currentThread().isInterrupted(),
                "awaitRunTerminal 必须保留中断标志，交由上层处理");
        verify(harnessJobMapper, atLeastOnce()).countNonTerminalByRun("run-interrupted");
    }

    @Test
    @DisplayName("H1-01：无 active run 时不查 Job 表（保持既有 stop 行为）")
    void noActiveRun_noJobQuery() {
        when(taskMapper.selectOne(any())).thenReturn(executingTask());
        when(taskRunService.findActiveRun(TASK_ID)).thenReturn(null);

        TaskStopData data = service.stop(USER_ID, TASK_ID);

        assertEquals("cancelled", data.getStatus());
        assertNull(data.getStopError());
        verify(harnessJobMapper, never()).countNonTerminalByRun(anyString());
    }

    private Task executingTask() {
        Task task = new Task();
        task.setId(TASK_ID);
        task.setUserId(USER_ID);
        task.setAgentId(5L);
        task.setStatus("executing");
        task.setIsDeleted(0);
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private static TaskRun activeRun(String runId) {
        TaskRun run = new TaskRun();
        run.setRunId(runId);
        run.setTaskId(TASK_ID);
        return run;
    }
}
