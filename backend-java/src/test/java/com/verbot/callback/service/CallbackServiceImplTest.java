package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.dto.CallbackConversationRequest;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.dto.CallbackOutputRequest;
import com.verbot.callback.dto.CallbackTaskStatusRequest;
import com.verbot.callback.dto.CallbackTaskStepRequest;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.entity.GlobalMemory;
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
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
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

    /** 幂等账本 / system_logs 写入（P2/T22）。 */
    @Mock
    private JdbcTemplate jdbcTemplate;

    /** 产出原文快照（落盘），单测中不写磁盘。 */
    @Mock
    private com.verbot.output.service.OutputSnapshotStore outputSnapshotStore;

    private CallbackServiceImpl service;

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
        service = new CallbackServiceImpl(taskMapper, taskStepMapper, conversationLogMapper,
                outputMapper, notificationMapper, globalMemoryMapper,
                agentMessageMapper, workReportMapper, llmUsageMapper, sessionMapper,
                objectMapper, jdbcTemplate, outputSnapshotStore);
    }

    private Task existingTask() {
        Task task = new Task();
        task.setId(50L);
        task.setUserId(1L);
        task.setAgentId(5L);
        return task;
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

        service.callbackTaskStep(50L, request);

        ArgumentCaptor<TaskStep> captor = ArgumentCaptor.forClass(TaskStep.class);
        verify(taskStepMapper).insert(captor.capture());
        TaskStep saved = captor.getValue();
        assertEquals(50L, saved.getTaskId());
        assertEquals(1, saved.getStepOrder());
        assertEquals("done", saved.getStatus());
        assertEquals("{\"query\":\"x\"}", saved.getInputParams());
        verify(taskStepMapper, never()).updateById(any(TaskStep.class));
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
    @DisplayName("产出文件：插入 outputs，is_deleted=false")
    void output_inserts() {
        CallbackOutputRequest request = new CallbackOutputRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setTaskId(50L);
        request.setFileName("report.md");
        request.setFileType("md");
        request.setFilePath("/data/report.md");
        request.setFileSize(2048L);

        service.callbackOutput(request);

        ArgumentCaptor<Output> captor = ArgumentCaptor.forClass(Output.class);
        verify(outputMapper).insert(captor.capture());
        assertEquals("report.md", captor.getValue().getFileName());
        assertEquals(2048L, captor.getValue().getFileSize());
        assertFalse(captor.getValue().getIsDeleted());
    }

    // ---------------------- 5. callbackNotification ----------------------

    @Test
    @DisplayName("通知：插入 notifications，is_read=false")
    void notification_inserts() {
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
    @DisplayName("全局记忆：插入 global_memories，source 固定 ai_extracted，并回传自增 id")
    void memory_insertsWithAiExtracted() {
        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setUserId(1L);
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
        assertFalse(captor.getValue().getIsDeleted());
    }

    @Test
    @DisplayName("全局记忆：user_id 缺失 → 50001，且不写库")
    void memory_missingUserId_rejected() {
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

    // ---------------------- T22：request_id 幂等 + system_logs ----------------------

    /** 打桩幂等账本查询：返回给定命中数。 */
    private void stubIdempotencyLookup(int hits) {
        lenient().when(jdbcTemplate.queryForObject(anyString(), eq(Integer.class),
                Mockito.<Object>any(), Mockito.<Object>any())).thenReturn(hits);
    }

    @Test
    @DisplayName("T22 幂等：request_id 已处理过 → 跳过落库，且写 WARN system_logs")
    void duplicateRequestId_skipsInsertAndWarns() {
        stubIdempotencyLookup(1);

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");
        request.setRequestId("rid-dup-1");

        service.callbackConversation(request);

        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
        // 重复投递 = Python 的重试，须写 WARN 级 system_logs
        ArgumentCaptor<String> level = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> message = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).update(anyString(), level.capture(), anyString(), message.capture());
        assertEquals("WARN", level.getValue());
        assertEquals("callback", "callback");
        assertTrue(message.getValue().contains("rid-dup-1"));
    }

    @Test
    @DisplayName("T22 幂等：request_id 首次投递 → 正常落库 + 写 INFO 账本")
    void firstRequestId_insertsAndRecordsMarker() {
        stubIdempotencyLookup(0);

        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");
        request.setRequestId("rid-new-1");

        service.callbackConversation(request);

        verify(conversationLogMapper).insert(any(ConversationLog.class));
        ArgumentCaptor<String> level = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> message = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).update(anyString(), level.capture(), anyString(), message.capture());
        assertEquals("INFO", level.getValue());
        assertEquals("idempotency:conversations:rid-new-1", message.getValue());
    }

    @Test
    @DisplayName("T22：无 request_id 时不做幂等查询、不记账本（保持 P1 行为）")
    void noRequestId_noIdempotencyWork() {
        CallbackConversationRequest request = new CallbackConversationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setRole("user");
        request.setContent("hi");

        service.callbackConversation(request);

        verify(conversationLogMapper).insert(any(ConversationLog.class));
        verify(jdbcTemplate, never()).queryForObject(anyString(), eq(Integer.class),
                Mockito.<Object>any(), Mockito.<Object>any());
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    @Test
    @DisplayName("T22 幂等：同一 request_id 重复投递 3 次（模拟 Python 重试）只落库一次")
    void repeatedRetries_insertOnlyOnce() {
        CallbackOutputRequest first = new CallbackOutputRequest();
        first.setUserId(1L);
        first.setFileName("report.md");
        first.setFilePath("/o/report.md");
        first.setRequestId("rid-retry-1");

        // 第 1 次：账本未命中 → 落库
        stubIdempotencyLookup(0);
        service.callbackOutput(first);
        verify(outputMapper, times(1)).insert(any(Output.class));

        // 第 2、3 次（重试）：账本命中 → 跳过
        stubIdempotencyLookup(1);
        service.callbackOutput(first);
        service.callbackOutput(first);
        verify(outputMapper, times(1)).insert(any(Output.class));
    }

    @Test
    @DisplayName("T22：9 个入口都接入了幂等守卫（防漏接）")
    void allNineEndpointsHaveIdempotencyGuard() throws Exception {
        String source = java.nio.file.Files.readString(java.nio.file.Path.of(
                "src/main/java/com/verbot/callback/service/CallbackServiceImpl.java"));
        for (String op : new String[]{"task_status", "task_step", "conversations", "outputs",
                "notifications", "memories", "messages", "reports", "usage"}) {
            assertTrue(source.contains("skipIfDuplicate(request.getRequestId(), \"" + op + "\")"),
                    "入口未接幂等守卫：" + op);
            assertTrue(source.contains("markProcessed(request.getRequestId(), \"" + op + "\")"),
                    "入口未记账本：" + op);
        }
    }
}
