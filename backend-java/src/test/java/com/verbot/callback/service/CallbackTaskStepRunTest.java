package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackTaskStepRequest;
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
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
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

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-07 task_steps.run_id 回调单测。
 *
 * <p>钉住：</p>
 * <ul>
 *   <li>回调行写入 {@code run_id}，事件 run 归属使用归一化后的值；</li>
 *   <li>幂等查询按 {@code (task_id, run_id, step_order)}：同 run 重复回调更新，
 *       不同 run 不互相覆盖（按 run_id 查询）；</li>
 *   <li>legacy 无 run_id：按 {@code run_id IS NULL} 查询并落 NULL（不伪造）。</li>
 * </ul>
 */
@ExtendWith(MockitoExtension.class)
class CallbackTaskStepRunTest {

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
        task.setStatus("executing");
        task.setIsDeleted(0);
        return task;
    }

    private CallbackTaskStepRequest request(String runId) {
        CallbackTaskStepRequest request = new CallbackTaskStepRequest();
        request.setStepOrder(1);
        request.setDescription("检索文件");
        request.setStatus("done");
        request.setRunId(runId);
        return request;
    }

    @Test
    @DisplayName("新步骤：run_id 落库并写入步骤事件 run 归属（去空白）")
    void taskStep_new_carriesRunId() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(taskStepMapper.selectOne(any())).thenReturn(null);

        service.callbackTaskStep(50L, request("  run-A  "));

        ArgumentCaptor<TaskStep> captor = ArgumentCaptor.forClass(TaskStep.class);
        verify(taskStepMapper).insert(captor.capture());
        assertEquals("run-A", captor.getValue().getRunId());

        ArgumentCaptor<EventStore.BusinessEvent> eventCaptor =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        assertEquals("run-A", eventCaptor.getValue().runId());
    }

    @Test
    @DisplayName("幂等查询：带 run_id 时按 (task_id, run_id, step_order)，同 run 更新不新增")
    void taskStep_duplicate_sameRunUpdates() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        TaskStep existing = new TaskStep();
        existing.setId(99L);
        existing.setRunId("run-A");
        when(taskStepMapper.selectOne(any())).thenReturn(existing);

        service.callbackTaskStep(50L, request("run-A"));

        verify(taskStepMapper).updateById(any(TaskStep.class));
        verify(taskStepMapper, never()).insert(any(TaskStep.class));

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<TaskStep>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskStepMapper).selectOne(captor.capture());
        assertTrue(captor.getValue().getSqlSegment().contains("run_id"),
                "幂等查询必须带 run_id：" + captor.getValue().getSqlSegment());
    }

    @Test
    @DisplayName("legacy 无 run_id：按 run_id IS NULL 查询并落 NULL（不伪造）")
    void taskStep_legacyNoRun_usesNullGroup() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(taskStepMapper.selectOne(any())).thenReturn(null);

        service.callbackTaskStep(50L, request(null));

        ArgumentCaptor<TaskStep> captor = ArgumentCaptor.forClass(TaskStep.class);
        verify(taskStepMapper).insert(captor.capture());
        org.junit.jupiter.api.Assertions.assertNull(captor.getValue().getRunId());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<TaskStep>> queryCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskStepMapper).selectOne(queryCaptor.capture());
        assertTrue(queryCaptor.getValue().getSqlSegment().contains("run_id IS NULL"),
                "legacy 查询必须按 NULL 组：" + queryCaptor.getValue().getSqlSegment());
    }

    @Test
    @DisplayName("run_id 超长（>36）：不截断冒充，按 NULL 落库")
    void taskStep_runIdTooLong_storedAsNull() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(taskStepMapper.selectOne(any())).thenReturn(null);
        // 走 isNull 分支：TaskStep.runId 为 null
        when(taskStepMapper.selectOne(any())).thenReturn(null);

        service.callbackTaskStep(50L, request("r".repeat(64)));

        ArgumentCaptor<TaskStep> captor = ArgumentCaptor.forClass(TaskStep.class);
        verify(taskStepMapper).insert(captor.capture());
        org.junit.jupiter.api.Assertions.assertNull(captor.getValue().getRunId());
    }
}