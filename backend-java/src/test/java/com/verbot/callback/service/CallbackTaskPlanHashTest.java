package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackTaskPlanRequest;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.LlmUsageMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.callback.mapper.ToolResultEventMapper;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.event.service.EventStore;
import com.verbot.output.service.OutputSnapshotStore;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.task.service.PlanHashSupport;
import com.verbot.task.service.TaskRunService;
import com.verbot.task.service.WorkspacePathGuard;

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

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-02 计划回调 hash/version 单测。
 *
 * <p>钉住：reportPlan 落库时由 Java 按**同一份序列化 JSON**重算 plan_hash，
 * 并在 SQL 内原子 {@code plan_version + 1}；空计划清空 hash，不指向旧计划。</p>
 */
@ExtendWith(MockitoExtension.class)
class CallbackTaskPlanHashTest {

    private static final String PLAN_JSON =
            "[{\"order\":1,\"description\":\"读取\",\"tool\":\"file_read\"}]";

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private ConversationLogMapper conversationLogMapper;
    @Mock
    private OutputMapper outputMapper;
    @Mock
    private NotificationMapper notificationMapper;
    @Mock
    private GlobalMemoryMapper globalMemoryMapper;
    @Mock
    private AgentMessageMapper agentMessageMapper;
    @Mock
    private WorkReportMapper workReportMapper;
    @Mock
    private LlmUsageMapper llmUsageMapper;
    @Mock
    private SessionMapper sessionMapper;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private OutputSnapshotStore outputSnapshotStore;
    @Mock
    private CallbackDedupStore callbackDedupStore;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private ToolResultEventMapper toolResultEventMapper;
    @Mock
    private EventStore eventStore;

    private CallbackServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
    }

    @BeforeEach
    void setUp() {
        service = new CallbackServiceImpl(taskMapper, agentMapper, taskStepMapper, conversationLogMapper,
                outputMapper, notificationMapper, globalMemoryMapper,
                agentMessageMapper, workReportMapper, llmUsageMapper, sessionMapper,
                objectMapper, jdbcTemplate, outputSnapshotStore, callbackDedupStore, taskRunService,
                toolResultEventMapper, eventStore, WorkspacePathGuard.defaults());
        lenient().when(callbackDedupStore.claim(any(), any(), any())).thenReturn(true);
    }

    private Task existingTask() {
        Task task = new Task();
        task.setId(50L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setStatus("planning");
        task.setIsDeleted(0);
        return task;
    }

    private CallbackTaskPlanRequest planRequest(List<TaskPlanStep> steps) {
        CallbackTaskPlanRequest request = new CallbackTaskPlanRequest();
        request.setRequestId("req-plan-1");
        request.setSteps(steps);
        return request;
    }

    @Test
    @DisplayName("计划回调：plan_hash 按落库 JSON 重算写入，plan_version 原子 +1")
    void callbackPlanWritesHashAndBumpsVersion() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(objectMapper.writeValueAsString(any())).thenReturn(PLAN_JSON);

        service.callbackTaskPlan(50L,
                planRequest(List.of(new TaskPlanStep(1, "读取", "file_read"))));

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<Task>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskMapper).update(isNull(), captor.capture());
        LambdaUpdateWrapper<Task> update = (LambdaUpdateWrapper<Task>) captor.getValue();
        String expectedHash = PlanHashSupport.sha256Hex(PLAN_JSON);
        assertTrue(update.getParamNameValuePairs().containsValue(expectedHash),
                "plan_hash 必须是落库 JSON 的 SHA-256");
        assertTrue(update.getSqlSet().contains("plan_version"),
                "plan_version 必须在 SQL 内原子 +1");
        assertTrue(update.getSqlSet().contains("plan_hash"));
    }

    @Test
    @DisplayName("空计划（steps=[]）：plan_steps 置空并清空 plan_hash（不指向旧计划），version 仍 +1")
    void callbackEmptyPlanClearsHash() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());

        service.callbackTaskPlan(50L, planRequest(List.of()));

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<Task>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskMapper).update(isNull(), captor.capture());
        LambdaUpdateWrapper<Task> update = (LambdaUpdateWrapper<Task>) captor.getValue();
        assertTrue(update.getSqlSet().contains("plan_steps"), "空计划必须覆盖 plan_steps：" + update.getSqlSet());
        assertTrue(update.getSqlSet().contains("plan_hash"), "空计划必须显式处理 plan_hash：" + update.getSqlSet());
        assertTrue(update.getSqlSet().contains("plan_version"), "空计划也要 version +1");
        assertTrue(update.getSqlSet().contains("plan_hash=null")
                        || update.getParamNameValuePairs().values().stream().anyMatch(v -> v == null),
                "空计划必须把 plan_hash 置空");
    }
}