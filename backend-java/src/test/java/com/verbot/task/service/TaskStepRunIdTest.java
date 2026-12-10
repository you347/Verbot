package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.response.TaskDetail;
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
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-07 task_steps.run_id 单测（Java 侧）。
 *
 * <p>钉住：派发时初始步骤写入 {@code run_id}、步骤序号按 run 内计数；
 * 详情把 {@code run_id} 透出（历史行 null 不伪造）。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskStepRunIdTest {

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

    @TempDir
    Path tempWorkspace;

    private TaskServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    @BeforeEach
    void setUp() {
        TaskWriteTxService writeTx = new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                taskDispatchLimiter, jdbcTemplate);
        service = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper,
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService,
                taskDispatchLimiter, taskStageService, writeTx,
                new WorkspacePathGuard(List.of(tempWorkspace.toString()), List.of(),
                        Path.of(System.getProperty("user.home"))));
        TaskMandateService.Mandate mandate = new TaskMandateService.Mandate(
                900L, Map.of("workspace_path", tempWorkspace.toString()), "pv", null);
        lenient().when(taskMandateService.assertActive(anyLong())).thenReturn(mandate);
        lenient().when(taskDispatchLimiter.tryAcquire(anyLong(), anyLong())).thenReturn(true);
    }

    private Task task(long id, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setStatus(status);
        task.setCommandMode("goal");
        task.setInputText("演示");
        task.setWorkspacePath(tempWorkspace.toString());
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    @Test
    @DisplayName("派发：初始步骤写入 run_id，且步骤序号按 run 内计数（selectCount 带 run_id）")
    void execute_initialStepCarriesRunId() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, "created"));

        Agent agent = new Agent();
        agent.setId(5L);
        agent.setUserId(1L);
        agent.setName("demo");
        agent.setApiKeyId(7L);
        agent.setIsDeleted(false);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("k");
        apiKey.setEncryptedKey("ENC");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("ENC")).thenReturn("sk-X");
        when(agentConfigAssembler.assemble(agent, apiKey, null)).thenReturn(new AgentConfigPayload());
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        TaskRun run = new TaskRun();
        run.setRunId("run-abc");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);
        when(taskStepMapper.selectCount(any())).thenReturn(0L);

        service.execute(1L, 50L);

        ArgumentCaptor<TaskStep> stepCaptor = ArgumentCaptor.forClass(TaskStep.class);
        verify(taskStepMapper).insert(stepCaptor.capture());
        assertEquals("run-abc", stepCaptor.getValue().getRunId());
        assertEquals(1, stepCaptor.getValue().getStepOrder());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<TaskStep>> countCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskStepMapper).selectCount(countCaptor.capture());
        assertTrue(countCaptor.getValue().getSqlSegment().contains("run_id"),
                "步骤序号必须在 run 内计数：" + countCaptor.getValue().getSqlSegment());
    }

    @Test
    @DisplayName("详情：步骤 run_id 透出；历史行 null 保持 null（不伪造）")
    void detail_carriesRunIdAndLegacyNull() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, "done"));

        TaskStep withRun = new TaskStep();
        withRun.setId(9L);
        withRun.setStepOrder(1);
        withRun.setRunId("run-abc");
        withRun.setDescription("检索");
        withRun.setStatus("done");

        TaskStep legacy = new TaskStep();
        legacy.setId(10L);
        legacy.setStepOrder(2);
        legacy.setDescription("旧步骤");
        legacy.setStatus("done");

        when(taskStepMapper.selectList(any())).thenReturn(List.of(withRun, legacy));

        TaskDetail detail = service.getDetail(1L, 50L);

        assertEquals("run-abc", detail.getSteps().get(0).getRunId());
        org.junit.jupiter.api.Assertions.assertNull(detail.getSteps().get(1).getRunId());
    }

    @Test
    @DisplayName("详情：stop 三字段原样透出（旧任务为 null）")
    void detail_carriesStopFields() {
        Task task = task(50L, "cancelled");
        task.setStopRequestedAt(LocalDateTime.of(2026, 11, 27, 10, 0));
        task.setStopConfirmedAt(LocalDateTime.of(2026, 11, 27, 10, 0, 2));
        task.setStopError("python timeout");
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStepMapper.selectList(any())).thenReturn(List.of());

        TaskDetail detail = service.getDetail(1L, 50L);

        assertEquals(task.getStopRequestedAt(), detail.getStopRequestedAt());
        assertEquals(task.getStopConfirmedAt(), detail.getStopConfirmedAt());
        assertEquals("python timeout", detail.getStopError());
    }
}