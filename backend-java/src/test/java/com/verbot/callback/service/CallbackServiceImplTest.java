package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.dto.CallbackTaskStepRequest;
import com.verbot.callback.dto.CallbackUsageRequest;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.entity.LlmUsage;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.LlmUsageMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.task.service.TaskRunService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.when;

/**
 * {@link CallbackServiceImpl} 单元测试（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖 T9 六入口落库：状态更新（存在/缺失/非法枚举）、步骤新增与重复回调幂等、
 * 对话/产出/通知/全局记忆插入、全局记忆 user_id 必填与 source=ai_extracted。</p>
 */
@ExtendWith(MockitoExtension.class)
class CallbackServiceImplTest {

    @Mock
    private TaskMapper taskMapper;
    /** Agent 归属真源（P5/R8，Backlog B7）。 */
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

    /** 会话表：assistant 消息落库后回填 session_id 并联动会话计数（P4.5 §5.1）。 */
    @Mock
    private SessionMapper sessionMapper;

    @Mock
    private ObjectMapper objectMapper;

    /** 重复投递审计写 system_logs（P2/T22；判重已改由 callback_dedup 承担）。 */
    @Mock
    private JdbcTemplate jdbcTemplate;

    /** 产出原文快照（落盘），单测中不写磁盘。 */
    @Mock
    private com.verbot.output.service.OutputSnapshotStore outputSnapshotStore;

    /** 回调幂等 claim（P5/V1）。 */
    @Mock
    private com.verbot.callback.dedup.CallbackDedupStore callbackDedupStore;

    /** 运行态真源（P5/V2）：run_id 绑定与心跳。 */
    @Mock
    private TaskRunService taskRunService;

    /** 工具结果账本（P6/A1）：只追加写 tool_result_events。 */
    @Mock
    private com.verbot.callback.mapper.ToolResultEventMapper toolResultEventMapper;

    /** canonical 事件写入（WB-3b）：与业务回调同事务；单测断言事件参数。 */
    @Mock
    private EventStore eventStore;

    private CallbackServiceImpl service;

    /** V2-A2：产出登记要求真实 workspace 与真实文件。 */
    @TempDir
    Path tempWorkspace;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
        TableInfoHelper.initTableInfo(assistant, ConversationLog.class);
        TableInfoHelper.initTableInfo(assistant, Output.class);
        TableInfoHelper.initTableInfo(assistant, Notification.class);
        TableInfoHelper.initTableInfo(assistant, GlobalMemory.class);
        TableInfoHelper.initTableInfo(assistant, Session.class);
    }

    @BeforeEach
    void setUp() {
        service = new CallbackServiceImpl(taskMapper, agentMapper, taskStepMapper, conversationLogMapper,
                outputMapper, notificationMapper, globalMemoryMapper,
                agentMessageMapper, workReportMapper, llmUsageMapper, sessionMapper,
                objectMapper, jdbcTemplate, outputSnapshotStore, callbackDedupStore, taskRunService,
                toolResultEventMapper, eventStore);
        // 默认视为首次投递（含无 request_id 的旧行为用例）；重复投递用例单独覆盖为 false。
        lenient().when(callbackDedupStore.claim(any(), any(), any())).thenReturn(true);
        // 默认 Agent 归属：agent 5 -> user 1（与 existingTask() 一致）；单测按需覆盖。
        lenient().when(agentMapper.selectById(anyLong())).thenAnswer(invocation -> {
            Agent agent = new Agent();
            agent.setId(invocation.getArgument(0));
            agent.setUserId(1L);
            return agent;
        });
    }

    private Task existingTask() {
        Task task = new Task();
        task.setId(50L);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setStatus("executing");
        task.setIsDeleted(0);
        task.setWorkspacePath(tempWorkspace.toString());
        return task;
    }

    private Path outputFile(String name) throws IOException {
        return Files.writeString(tempWorkspace.resolve(name), "demo");
    }

    private Task taskWithStatus(String status) {
        Task task = existingTask();
        task.setStatus(status);
        return task;
    }

    private static TaskRun runWithState(String runId, String state) {
        TaskRun run = new TaskRun();
        run.setRunId(runId);
        run.setTaskId(50L);
        run.setState(state);
        return run;
    }

    private static CallbackTaskStatusRequest statusRequest(String status, String runId, String requestId) {
        CallbackTaskStatusRequest request = new CallbackTaskStatusRequest();
        request.setStatus(status);
        request.setRunId(runId);
        request.setRequestId(requestId);
        return request;
    }

    /** B3：被拒绝的回调只能写一条 task_events(report_rejected)，不得写任务/步骤/run，也不得 claim。 */
    private void verifyRejectedWritesOnlyEvent() {
        verify(taskMapper, never()).update(isNull(), any());
        verify(taskStepMapper, never()).update(isNull(), any());
        verify(taskRunService, never()).markRunning(anyString(), any());
        verify(taskRunService, never()).recordReport(anyString(), any(), any());
        verify(taskRunService, never()).markEnded(anyString(), anyString(), any(), any());
        verify(callbackDedupStore, never()).claim(any(), any(), any());
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "report_rejected".equals(e.eventType()) && Long.valueOf(50L).equals(e.taskId())));
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    // ---------------------- 1. callbackTaskStatus ----------------------

    @Test
    @DisplayName("任务状态：合法 → 更新 tasks（含可选字段）")
    void taskStatus_valid_updates() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        CallbackTaskStatusRequest request = new CallbackTaskStatusRequest();
        request.setStatus("done");
        request.setResultSummary("完成");

        service.callbackTaskStatus(50L, request);

        verify(taskMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("任务状态：目标任务不存在 → 50001")
    void taskStatus_taskMissing_internalError() {
        when(taskMapper.selectById(50L)).thenReturn(null);

        CallbackTaskStatusRequest request = new CallbackTaskStatusRequest();
        request.setStatus("executing");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackTaskStatus(50L, request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("任务状态：契约外枚举（completed）→ 50001，且不写库")
    void taskStatus_invalidEnum_rejected() {
        CallbackTaskStatusRequest request = new CallbackTaskStatusRequest();
        request.setStatus("completed");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackTaskStatus(50L, request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(taskMapper, never()).update(isNull(), any());
    }

    // ---------------------- 2. callbackTaskStep ----------------------

    @Test
    @DisplayName("任务步骤：新步骤 → 插入 task_steps 且 input_params 序列化为 JSON")
    void taskStep_new_inserts() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(taskStepMapper.selectOne(any())).thenReturn(null);
        when(objectMapper.writeValueAsString(any())).thenReturn("{\"query\":\"x\"}");

        CallbackTaskStepRequest request = new CallbackTaskStepRequest();
        request.setStepOrder(1);
        request.setDescription("检索文件");
        request.setToolUsed("file_search");
        request.setStatus("done");
        request.setInputParams(Map.of("query", "x"));
        request.setRunId("run-1");

        service.callbackTaskStep(50L, request);

        ArgumentCaptor<TaskStep> captor = ArgumentCaptor.forClass(TaskStep.class);
        verify(taskStepMapper).insert(captor.capture());
        TaskStep saved = captor.getValue();
        assertEquals(50L, saved.getTaskId());
        assertEquals(1, saved.getStepOrder());
        assertEquals("done", saved.getStatus());
        assertEquals("{\"query\":\"x\"}", saved.getInputParams());
        verify(taskStepMapper, never()).updateById(any(TaskStep.class));
        // WB-4 收口：步骤事件必须带 run_id 归属（缺省时保持 NULL，由 DTO 默认空值决定）。
        ArgumentCaptor<EventStore.BusinessEvent> eventCaptor =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        assertEquals("task_step_finished", eventCaptor.getValue().eventType());
        assertEquals("run-1", eventCaptor.getValue().runId());
    }

    @Test
    @DisplayName("任务步骤：重复回调同一 (task_id, step_order) → 更新而非重复插入（幂等）")
    void taskStep_duplicate_updates() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        TaskStep existing = new TaskStep();
        existing.setId(99L);
        when(taskStepMapper.selectOne(any())).thenReturn(existing);

        CallbackTaskStepRequest request = new CallbackTaskStepRequest();
        request.setStepOrder(1);
        request.setDescription("检索文件");
        request.setStatus("done");

        service.callbackTaskStep(50L, request);

        verify(taskStepMapper).updateById(any(TaskStep.class));
        verify(taskStepMapper, never()).insert(any(TaskStep.class));
    }

    @Test
    @DisplayName("任务步骤：step_order 非法（0）→ 50001")
    void taskStep_invalidOrder_rejected() {
        CallbackTaskStepRequest request = new CallbackTaskStepRequest();
        request.setStepOrder(0);
        request.setDescription("x");
        request.setStatus("done");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackTaskStep(50L, request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }

    // ---------------------- 3. callbackConversation ----------------------

    @Test
    @DisplayName("对话日志：插入 conversation_logs 且 metadata 序列化")
    void conversation_inserts() {
        when(objectMapper.writeValueAsString(any())).thenReturn("{\"latency_ms\":12}");

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setRole("assistant");
        request.setContent("你好");
        request.setTokenCount(3);
        request.setMetadata(Map.of("latency_ms", 12));

        service.callbackConversation(request);

        ArgumentCaptor<ConversationLog> captor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(captor.capture());
        assertEquals(1L, captor.getValue().getUserId());
        assertEquals("assistant", captor.getValue().getRole());
        assertEquals("{\"latency_ms\":12}", captor.getValue().getMetadata());
    }

    // ---------------------- 4. callbackOutput ----------------------

    @Test
    @DisplayName("产出文件：插入 outputs，is_deleted=false（旧 writer 不传 lineage → 三列 NULL）")
    void output_inserts() throws IOException {
        Path file = outputFile("report.md");
        when(taskMapper.selectById(50L)).thenReturn(existingTask());

        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setFileName("report.md");
        request.setFileType("md");
        request.setFilePath(file.toString());
        request.setFileSize(2048L);

        service.callbackOutput(request);

        ArgumentCaptor<Output> captor = ArgumentCaptor.forClass(Output.class);
        verify(outputMapper).insert(captor.capture());
        assertEquals("report.md", captor.getValue().getFileName());
        assertEquals(2048L, captor.getValue().getFileSize());
        assertFalse(captor.getValue().getIsDeleted());
        // D1-2：旧行不伪造来源
        assertNull(captor.getValue().getRunId());
        assertNull(captor.getValue().getStepOrder());
        assertNull(captor.getValue().getSourceTool());
    }

    @Test
    @DisplayName("产出文件（D1-2）：run_id 属于该 task → 三字段落库，事件 payload additive 引用")
    void output_lineage_persistedAndReferenced() throws IOException {
        String runId = "11111111-2222-3333-4444-555555555555";
        Path file = outputFile("report.docx");
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        when(taskRunService.findByRunIdAndTaskId(runId, 50L)).thenReturn(runWithState(runId, "running"));
        when(outputMapper.insert(any(Output.class))).thenAnswer(invocation -> {
            Output entity = invocation.getArgument(0);
            entity.setId(77L);
            return 1;
        });

        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setRequestId("req-lineage-1");
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setFileName("report.docx");
        request.setFileType("word");
        request.setFilePath(file.toString());
        request.setFileSize(4096L);
        request.setRunId(" " + runId + " ");
        request.setStepOrder(3);
        request.setSourceTool(" office_docx_write ");

        service.callbackOutput(request);

        ArgumentCaptor<Output> captor = ArgumentCaptor.forClass(Output.class);
        verify(outputMapper).insert(captor.capture());
        Output saved = captor.getValue();
        assertEquals(runId, saved.getRunId());
        assertEquals(3, saved.getStepOrder());
        assertEquals("office_docx_write", saved.getSourceTool());
        verify(outputSnapshotStore).save(eq(77L), eq(file.toRealPath().toString()));

        // artifact_created 与 outputs 同事务；payload 带 run_id/step_order/source_tool（additive）
        ArgumentCaptor<EventStore.BusinessEvent> eventCaptor =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        assertEquals("artifact_created", eventCaptor.getValue().eventType());
        assertEquals("artifact:77", eventCaptor.getValue().semanticKey());
        ArgumentCaptor<Object> jsonCaptor = ArgumentCaptor.forClass(Object.class);
        verify(objectMapper).writeValueAsString(jsonCaptor.capture());
        @SuppressWarnings("unchecked")
        Map<String, Object> payload = (Map<String, Object>) jsonCaptor.getValue();
        assertEquals(runId, payload.get("run_id"));
        assertEquals(3, payload.get("step_order"));
        assertEquals("office_docx_write", payload.get("source_tool"));
    }

    @Test
    @DisplayName("产出文件（D1-2）：run_id 不属于该 task → 40001，不落行、不消耗幂等键")
    void output_runNotOwned_rejected() {
        when(taskRunService.findByRunIdAndTaskId("run-other", 50L)).thenReturn(null);

        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setRequestId("req-lineage-2");
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setFileName("a.txt");
        request.setFileType("txt");
        request.setFilePath("/data/a.txt");
        request.setRunId("run-other");
        request.setStepOrder(1);
        request.setSourceTool("file_write");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackOutput(request));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(outputMapper, never()).insert(any(Output.class));
        verify(callbackDedupStore, never()).claim(any(), any(), any());
    }

    @Test
    @DisplayName("产出文件（D1-2）：带 run_id 但无 task_id → 40001（归属不可校验，不落行）")
    void output_runWithoutTask_rejected() {
        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setFileName("a.txt");
        request.setFileType("txt");
        request.setFilePath("/data/a.txt");
        request.setRunId("run-orphan");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackOutput(request));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(outputMapper, never()).insert(any(Output.class));
        verify(callbackDedupStore, never()).claim(any(), any(), any());
    }

    @Test
    @DisplayName("产出文件（D1-2）：step_order 非法（0）→ 40001，不落行")
    void output_invalidStepOrder_rejected() {
        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setFileName("a.txt");
        request.setFileType("txt");
        request.setFilePath("/data/a.txt");
        request.setStepOrder(0);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackOutput(request));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(outputMapper, never()).insert(any(Output.class));
    }

    // ---------------------- 5. callbackNotification ----------------------

    @Test
    @DisplayName("通知：插入 notifications，is_read=false")
    void notification_inserts() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        CallbackNotificationRequest request = new CallbackNotificationRequest();
        request.setUserId(1L);
        request.setType("task_done");
        request.setTitle("任务完成");
        request.setContent("已完成");
        request.setTaskId(50L);

        service.callbackNotification(request);

        ArgumentCaptor<Notification> captor = ArgumentCaptor.forClass(Notification.class);
        verify(notificationMapper).insert(captor.capture());
        assertEquals("task_done", captor.getValue().getType());
        assertFalse(captor.getValue().getIsRead());
    }

    // ---------------------- 6. callbackMemory ----------------------

    @Test
    @DisplayName("全局记忆：插入 global_memories，source=ai_extracted + review_status=pending，并回传自增 id")
    void memory_insertsWithAiExtracted() {
        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setCategory("preference");
        request.setContent("喜欢深色主题");
        // 模拟 MyBatis-Plus IdType.AUTO 的 insert 行为：把自增主键回填到实体上。
        when(globalMemoryMapper.insert(any(GlobalMemory.class))).thenAnswer(invocation -> {
            GlobalMemory entity = invocation.getArgument(0);
            entity.setId(88L);
            return 1;
        });

        Long memoryId = service.callbackMemory(request);

        assertEquals(88L, memoryId);
        ArgumentCaptor<GlobalMemory> captor = ArgumentCaptor.forClass(GlobalMemory.class);
        verify(globalMemoryMapper).insert(captor.capture());
        assertEquals(1L, captor.getValue().getUserId());
        assertEquals("ai_extracted", captor.getValue().getSource());
        assertEquals("pending", captor.getValue().getReviewStatus(),
                "R-09：AI 抽取的记忆必须待审核，不得直接 approved");
        assertNull(captor.getValue().getApprovedBy());
        assertNull(captor.getValue().getApprovedAt());
        assertFalse(captor.getValue().getIsDeleted());
    }

    @Test
    @DisplayName("全局记忆：无可核验归属（无 agent_id）→ 50001，且不写库")
    void memory_missingOwner_rejected() {
        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setCategory("preference");
        request.setContent("x");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackMemory(request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(globalMemoryMapper, never()).insert(any(GlobalMemory.class));
    }

    @Test
    @DisplayName("对话日志：无 metadata 时不序列化（null）")
    void conversation_withoutMetadata_storesNull() {
        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");

        service.callbackConversation(request);

        ArgumentCaptor<ConversationLog> captor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(captor.capture());
        assertNull(captor.getValue().getMetadata());
        verify(objectMapper, never()).writeValueAsString(any());
    }

    // ---------------------- P5/V1：callback_dedup claim ----------------------

    @Test
    @DisplayName("V1：claim=false（重复投递）→ 不写业务，仅写 WARN 审计")
    void duplicateClaim_skipsBusinessWrite() {
        when(callbackDedupStore.claim(eq("conversations"), eq("rid-dup-1"), any())).thenReturn(false);

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");
        request.setRequestId("rid-dup-1");

        service.callbackConversation(request);

        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
        // 重复投递 = Python 的重试，保留 WARN 级 system_logs 作为审计
        ArgumentCaptor<String> level = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> message = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).update(anyString(), level.capture(), anyString(), message.capture());
        assertEquals("WARN", level.getValue());
        assertTrue(message.getValue().contains("rid-dup-1"));
    }

    @Test
    @DisplayName("V1：claim=true（首次投递）→ 正常落库，不再写 INFO 账本")
    void firstClaim_insertsBusiness() {
        when(callbackDedupStore.claim(eq("conversations"), eq("rid-new-1"), any())).thenReturn(true);

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");
        request.setRequestId("rid-new-1");

        service.callbackConversation(request);

        verify(conversationLogMapper).insert(any(ConversationLog.class));
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    @Test
    @DisplayName("V1：无 request_id → 仍按旧行为处理（claim 返回 true，业务照常落库）")
    void noRequestId_keepsLegacyBehavior() {
        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");

        service.callbackConversation(request);

        verify(conversationLogMapper).insert(any(ConversationLog.class));
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    @Test
    @DisplayName("V1：同一 request_id 重复投递 3 次（模拟 Python 重试）只落库一次")
    void repeatedRetries_insertOnlyOnce() throws IOException {
        when(callbackDedupStore.claim(eq("outputs"), eq("rid-retry-1"), any()))
                .thenReturn(true, false, false);
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        Path file = outputFile("retry-report.md");

        CallbackOutputRequest first = new CallbackOutputRequest();
        first.setUserId(1L);
        first.setAgentId(5L);
        first.setTaskId(50L);
        first.setFileName("report.md");
        first.setFilePath(file.toString());
        first.setRequestId("rid-retry-1");

        // 第 1 次：claim 成功 → 落库
        service.callbackOutput(first);
        // 第 2、3 次（重试）：claim 失败 → 跳过
        service.callbackOutput(first);
        service.callbackOutput(first);

        verify(outputMapper, times(1)).insert(any(Output.class));
    }

    @Test
    @DisplayName("V1：10 个入口都接入了 callback_dedup claim（防漏接）")
    void allTenEndpointsHaveClaimGuard() throws Exception {
        String source = java.nio.file.Files.readString(java.nio.file.Path.of(
                "src/main/java/com/verbot/callback/service/CallbackServiceImpl.java"));
        String[] ops = {"task_plan", "task_status", "task_step", "conversations", "outputs",
                "notifications", "memories", "messages", "reports", "usage"};
        for (String op : ops) {
            assertTrue(source.contains("claim(request.getRequestId(), \"" + op + "\""),
                    "入口未接 claim：" + op);
        }
        assertFalse(source.contains("skipIfDuplicate(request.getRequestId()"),
                "旧的 system_logs 先查后写判重仍在使用");
        assertFalse(source.contains("markProcessed(request.getRequestId()"),
                "旧的 system_logs 账本写入仍在使用");
    }

    // ---------------------- P5/R8：回调身份以 DB 归属为真源（B7） ----------------------

    @Test
    @DisplayName("R8：伪造 user_id（与 task 归属不一致）→ 50001，且不写库、不消耗幂等键")
    void conversation_forgedUserId_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(2L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setRole("user");
        request.setContent("伪造");
        request.setRequestId("rid-forged");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackConversation(request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
        verify(callbackDedupStore, never()).claim(any(), any(), any());
    }

    @Test
    @DisplayName("R8：body 缺 user_id → 以 tasks 归属回填，不影响落库")
    void conversation_missingUserId_filledFromTask() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setTaskId(50L);
        request.setRole("assistant");
        request.setContent("hi");

        service.callbackConversation(request);

        ArgumentCaptor<ConversationLog> captor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(captor.capture());
        assertEquals(1L, captor.getValue().getUserId());
        assertEquals(5L, captor.getValue().getAgentId());
    }

    @Test
    @DisplayName("R8：agent_id 属于其他用户 → 50001（防止跨用户冒名）")
    void conversation_agentOfAnotherUser_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(existingTask());
        Agent foreignAgent = new Agent();
        foreignAgent.setId(9L);
        foreignAgent.setUserId(2L);
        when(agentMapper.selectById(9L)).thenReturn(foreignAgent);

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(9L);
        request.setTaskId(50L);
        request.setRole("user");
        request.setContent("hi");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackConversation(request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
    }

    @Test
    @DisplayName("R8：全局记忆无 user_id → 按 agent_id 反查 agents.user_id 落库")
    void memory_userIdResolvedFromAgent() {
        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setAgentId(5L);
        request.setCategory("preference");
        request.setContent("喜欢深色主题");

        service.callbackMemory(request);

        ArgumentCaptor<GlobalMemory> captor = ArgumentCaptor.forClass(GlobalMemory.class);
        verify(globalMemoryMapper).insert(captor.capture());
        assertEquals(1L, captor.getValue().getUserId());
        assertEquals("pending", captor.getValue().getReviewStatus());
    }

    @Test
    @DisplayName("R8：全局记忆 agent_id 查不到 → 50001，且不写库")
    void memory_agentNotFound_rejected() {
        when(agentMapper.selectById(77L)).thenReturn(null);

        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setUserId(1L);
        request.setAgentId(77L);
        request.setCategory("preference");
        request.setContent("x");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackMemory(request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(globalMemoryMapper, never()).insert(any(GlobalMemory.class));
    }

    @Test
    @DisplayName("R8：用量声明 user_id 但无 task/agent 可核验 → 50001")
    void usage_declaredIdentityUnverifiable_rejected() {
        CallbackUsageRequest request = new CallbackUsageRequest();
        request.setUserId(2L);
        request.setModelName("claude-sonnet-4-5");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackUsage(request));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(llmUsageMapper, never()).insert(any(LlmUsage.class));
    }

    @Test
    @DisplayName("R8：用量无任何身份 → 允许落库（系统级调用不伪造归属）")
    void usage_withoutIdentity_allowed() {
        CallbackUsageRequest request = new CallbackUsageRequest();
        request.setModelName("claude-sonnet-4-5");
        request.setInputTokens(10);
        request.setOutputTokens(5);

        service.callbackUsage(request);

        ArgumentCaptor<LlmUsage> captor = ArgumentCaptor.forClass(LlmUsage.class);
        verify(llmUsageMapper).insert(captor.capture());
        assertNull(captor.getValue().getUserId());
        assertNull(captor.getValue().getAgentId());
    }

    // ---------------------- P5/B3：回调乱序与 run 缺失守卫 ----------------------

    @Test
    @DisplayName("B3：done 后收到 executing → 不改库，只写 report_rejected，不消耗 request_id")
    void taskStatus_doneThenExecuting_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("done"));

        service.callbackTaskStatus(50L, statusRequest("executing", null, "rid-b3-1"));

        verifyRejectedWritesOnlyEvent();
    }

    @Test
    @DisplayName("B3：cancelled 后收到 done（终态互换）→ 不改库")
    void taskStatus_cancelledThenDone_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("cancelled"));

        service.callbackTaskStatus(50L, statusRequest("done", "run-late", "rid-b3-2"));

        verifyRejectedWritesOnlyEvent();
        verify(taskRunService, never()).findByRunIdAndTaskId(anyString(), anyLong());
    }

    @Test
    @DisplayName("B3：已软删除任务收到回调 → 不复活、不改库")
    void taskStatus_softDeleted_rejected() {
        Task deleted = taskWithStatus("cancelled");
        deleted.setIsDeleted(1);
        when(taskMapper.selectById(50L)).thenReturn(deleted);

        service.callbackTaskStatus(50L, statusRequest("done", "run-x", "rid-b3-3"));

        verifyRejectedWritesOnlyEvent();
        verify(taskRunService, never()).findByRunIdAndTaskId(anyString(), anyLong());
    }

    @Test
    @DisplayName("B3：同一终态重复投递 → 幂等消费 request_id，不写业务表")
    void taskStatus_terminalSameStatus_idempotent() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("done"));

        service.callbackTaskStatus(50L, statusRequest("done", null, "rid-b3-4"));

        verify(callbackDedupStore).claim(eq("task_status"), eq("rid-b3-4"), eq(50L));
        verify(taskMapper, never()).update(isNull(), any());
        verify(taskStepMapper, never()).update(isNull(), any());
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    @Test
    @DisplayName("B3：带 run_id 但 run 不存在 → 拒绝推进")
    void taskStatus_runNotFound_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("executing"));
        when(taskRunService.findByRunIdAndTaskId("missing-run", 50L)).thenReturn(null);

        service.callbackTaskStatus(50L, statusRequest("done", "missing-run", "rid-b3-5"));

        verifyRejectedWritesOnlyEvent();
    }

    @Test
    @DisplayName("B3：带 run_id 但 run 已 ended → 拒绝推进")
    void taskStatus_runEnded_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("executing"));
        when(taskRunService.findByRunIdAndTaskId("run-ended", 50L))
                .thenReturn(runWithState("run-ended", "ended"));

        service.callbackTaskStatus(50L, statusRequest("done", "run-ended", "rid-b3-6"));

        verifyRejectedWritesOnlyEvent();
    }

    @Test
    @DisplayName("B3：active run + executing→done → 任务与 run 均收口，写 run_ended 而非拒绝事件")
    void taskStatus_activeRun_executingToDone_applies() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("executing"));
        when(taskRunService.findByRunIdAndTaskId("run-ok", 50L))
                .thenReturn(runWithState("run-ok", "running"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        CallbackTaskStatusRequest request = statusRequest("done", "run-ok", "rid-b3-7");
        request.setResultSummary("完成");

        service.callbackTaskStatus(50L, request);

        verify(callbackDedupStore).claim(eq("task_status"), eq("rid-b3-7"), eq(50L));
        verify(taskMapper).update(isNull(), any());
        verify(taskRunService).markEnded(eq("run-ok"), eq("completed"), eq("done"), eq("完成"));
        verify(taskStepMapper).update(isNull(), any());
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    @Test
    @DisplayName("B3：旧协议（无 run_id）反向迁移 executing→planning → 拒绝")
    void taskStatus_legacyIllegalTransition_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("executing"));

        service.callbackTaskStatus(50L, statusRequest("planning", null, "rid-b3-8"));

        verifyRejectedWritesOnlyEvent();
    }

    @Test
    @DisplayName("B3：旧协议（无 run_id）允许 executing→done")
    void taskStatus_legacyExecutingToDone_applies() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("executing"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.callbackTaskStatus(50L, statusRequest("done", null, "rid-b3-9"));

        verify(callbackDedupStore).claim(eq("task_status"), eq("rid-b3-9"), eq(50L));
        verify(taskMapper).update(isNull(), any());
        verify(taskRunService, never()).markEnded(anyString(), anyString(), any(), any());
    }

    @Test
    @DisplayName("B3：校验后并发终态迁移（条件更新 0 行）→ 不推进 run，只补拒绝事件")
    void taskStatus_concurrentStateChange_rejected() {
        when(taskMapper.selectById(50L)).thenReturn(taskWithStatus("executing"), taskWithStatus("done"));
        when(taskRunService.findByRunIdAndTaskId("run-race", 50L))
                .thenReturn(runWithState("run-race", "running"));
        when(taskMapper.update(isNull(), any())).thenReturn(0);

        service.callbackTaskStatus(50L, statusRequest("done", "run-race", "rid-b3-10"));

        verify(callbackDedupStore).claim(eq("task_status"), eq("rid-b3-10"), eq(50L));
        verify(taskRunService, never()).markEnded(anyString(), anyString(), any(), any());
        verify(taskStepMapper, never()).update(isNull(), any());
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "report_rejected".equals(e.eventType()) && Long.valueOf(50L).equals(e.taskId())));
    }
}
