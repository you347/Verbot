package com.verbot.session.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.response.SessionMessageData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskService;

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
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;

import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link SessionMessageServiceImpl} 单元测试（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖设计 §5.2 的九步事务：{@code FOR UPDATE} 串行化、首次建会话校验、
 * 会话可用性校验、waiting_input 续写 / 终态新开、脏数据 50001、
 * 404 降级新开，以及 P2 阶段 {@code write-user-message=false} 不重复计数。</p>
 *
 * <p>测试环境里 {@code TransactionSynchronizationManager} 未激活，
 * 因此 {@code registerAfterCommit} 会同步直调派发逻辑（不依赖真实事务）。</p>
 */
@ExtendWith(MockitoExtension.class)
class SessionMessageServiceImplTest {

    private static final long USER_ID = 1L;

    private static final String SESSION_ID = "s-a";

    @Mock
    private SessionMapper sessionMapper;

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private ConversationLogMapper conversationLogMapper;

    @Mock
    private TaskService taskService;

    @Mock
    private PlatformTransactionManager transactionManager;

    /** canonical 事件写入（WB-3b D6）：message_user_submitted 与消息同事务。 */
    @Mock
    private com.verbot.event.service.EventStore eventStore;

    /** V2-A2：真实临时工作区（Windows 上 /tmp 不是绝对路径）。 */
    @TempDir
    Path tempWorkspace;

    private com.verbot.task.service.WorkspacePathGuard workspacePathGuard;

    private SessionMessageServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Session.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, ConversationLog.class);
    }

    @BeforeEach
    void setUp() {
        workspacePathGuard = new com.verbot.task.service.WorkspacePathGuard(
                List.of(tempWorkspace.toString()), List.of(),
                Path.of(System.getProperty("user.home")));
        service = new SessionMessageServiceImpl(sessionMapper, taskMapper, conversationLogMapper,
                taskService, transactionManager, eventStore, false, workspacePathGuard);
    }

    // ---------------------- 参数校验 ----------------------

    @Test
    @DisplayName("session_id 为空 → 40001")
    void send_blankSessionId() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, "   ", textRequest("你好")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("content 全空白 → 40001")
    void send_blankContent() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, textRequest("   ")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("input_type 非法 → 40001")
    void send_invalidInputType() {
        SessionMessageRequest request = textRequest("你好");
        request.setInputType("video");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    // ---------------------- 首次建会话 ----------------------

    @Test
    @DisplayName("首次消息缺 agent_id → 40001")
    void send_firstMessageWithoutAgentId() {
        SessionMessageRequest request = textRequest("你好");
        request.setWorkspacePath("/tmp/ws");
        request.setCommandMode("goal");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("首次消息缺 workspace_path → 默认工作区懒创建（不再 40001）")
    void send_firstMessageWithBlankWorkspaceLazilyCreatesDefault() throws Exception {
        java.nio.file.Path defaultRoot = tempWorkspace.resolve("default-ws");
        service.setWorkspacePathResolver(new com.verbot.workspace.service.WorkspacePathResolver(
                workspacePathGuard, null, tempWorkspace.toString(), defaultRoot));
        when(taskService.create(eq(USER_ID), any(TaskCreateRequest.class)))
                .thenReturn(new TaskCreateData(100L, "created", LocalDateTime.now()));
        when(taskMapper.selectById(100L)).thenReturn(task(100L, "created"));

        SessionMessageRequest request = textRequest("你好");
        request.setAgentId(5L);
        request.setCommandMode("goal");

        SessionMessageData data = service.send(USER_ID, SESSION_ID, request);

        ArgumentCaptor<Session> sessionCaptor = ArgumentCaptor.forClass(Session.class);
        verify(sessionMapper).insert(sessionCaptor.capture());
        java.nio.file.Path created = java.nio.file.Path.of(sessionCaptor.getValue().getWorkspacePath());
        assertTrue(java.nio.file.Files.isDirectory(created), "默认工作区目录应真实创建");
        assertEquals(defaultRoot.toRealPath(), created.getParent());
        assertTrue(created.getFileName().toString().matches("\\d{8}-\\d{6}-[0-9a-z]{4}"));
        assertEquals("created", data.getAction());
        assertEquals(100L, data.getTaskId());
    }

    @Test
    @DisplayName("首次消息缺 command_mode → 40001")
    void send_firstMessageWithoutCommandMode() {
        SessionMessageRequest request = textRequest("你好");
        request.setAgentId(5L);
        request.setWorkspacePath("/tmp/ws");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("首次消息：建会话（标题取内容、工作区去空白）后新开任务并 execute")
    void send_firstMessageCreatesSessionAndTask() {
        when(taskService.create(eq(USER_ID), any(TaskCreateRequest.class)))
                .thenReturn(new TaskCreateData(100L, "created", LocalDateTime.now()));
        when(taskMapper.selectById(100L)).thenReturn(task(100L, "created"));

        SessionMessageRequest request = textRequest("帮我写周报");
        request.setAgentId(5L);
        request.setWorkspacePath("  " + tempWorkspace + "  ");
        request.setCommandMode("goal");

        SessionMessageData data = service.send(USER_ID, SESSION_ID, request);

        ArgumentCaptor<Session> sessionCaptor = ArgumentCaptor.forClass(Session.class);
        verify(sessionMapper).insert(sessionCaptor.capture());
        Session inserted = sessionCaptor.getValue();
        assertEquals(SESSION_ID, inserted.getSessionId());
        assertEquals(USER_ID, inserted.getUserId().longValue());
        assertEquals(5L, inserted.getAgentId().longValue());
        assertEquals(tempWorkspace.toString(), inserted.getWorkspacePath());
        assertEquals("帮我写周报", inserted.getTitle());
        assertEquals("active", inserted.getStatus());
        assertEquals(0, inserted.getTaskCount().intValue());

        assertEquals("created", data.getAction());
        assertEquals(100L, data.getTaskId());
        assertEquals("executing", data.getStatus());
        verify(taskService).execute(USER_ID, 100L);

        ArgumentCaptor<TaskCreateRequest> createCaptor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).create(eq(USER_ID), createCaptor.capture());
        assertEquals("workspace_write", createCaptor.getValue().getPermissionMode());
    }

    @Test
    @DisplayName("串行化：读取会话时带 FOR UPDATE")
    void send_serializesWithForUpdate() {
        Session session = session("active", 70L);
        when(sessionMapper.selectOne(any())).thenReturn(session);
        when(taskMapper.selectOne(any())).thenReturn(waitingInputTask(70L, "plan"));

        service.send(USER_ID, SESSION_ID, textRequest("继续"));

        ArgumentCaptor<Wrapper<Session>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(sessionMapper).selectOne(captor.capture());
        assertTrue(String.valueOf(captor.getValue().getSqlSegment()).contains("FOR UPDATE"));
    }

    // ---------------------- 会话可用性校验 ----------------------

    @Test
    @DisplayName("会话不属于当前用户 → 40401（不区分不存在）")
    void send_sessionOfOtherUser() {
        Session session = session("active", null);
        session.setUserId(2L);
        when(sessionMapper.selectOne(any())).thenReturn(session);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, textRequest("你好")));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("已归档会话 → 40001")
    void send_archivedSession() {
        when(sessionMapper.selectOne(any())).thenReturn(session("archived", null));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, textRequest("你好")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("agent_id 与会话绑定不一致 → 40001")
    void send_agentMismatch() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", null));
        SessionMessageRequest request = textRequest("你好");
        request.setAgentId(6L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("workspace_path 与会话绑定不一致 → 40001")
    void send_workspaceMismatch() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", null));
        SessionMessageRequest request = textRequest("你好");
        request.setWorkspacePath(tempWorkspace.resolve("other").toString());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    // ---------------------- 任务路由 ----------------------

    @Test
    @DisplayName("最新任务非终态且非 waiting_input → 40001")
    void send_latestTaskRunning() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(task(70L, "executing"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, textRequest("你好")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskService, never()).create(anyLong(), any());
    }

    @Test
    @DisplayName("最新任务 waiting_input → 续写 replyInput，不新建任务")
    void send_waitingInputResumes() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(waitingInputTask(70L, "plan"));

        SessionMessageData data = service.send(USER_ID, SESSION_ID, textRequest("继续"));

        assertEquals("input", data.getAction());
        assertEquals(70L, data.getTaskId());
        ArgumentCaptor<TaskInputRequest> captor = ArgumentCaptor.forClass(TaskInputRequest.class);
        verify(taskService).replyInput(eq(USER_ID), eq(70L), captor.capture());
        assertEquals("继续", captor.getValue().getContent());
        assertEquals("text", captor.getValue().getInputType());
        verify(taskService, never()).create(anyLong(), any());
        verify(taskService, never()).execute(anyLong(), anyLong());
    }

    @Test
    @DisplayName("waiting_input 续写：请求携带其他权限也被忽略，沿用原任务权限")
    void send_waitingInputIgnoresRequestedPermission() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        Task waiting = waitingInputTask(70L, "plan");
        waiting.setPermissionMode("danger_full_access");
        when(taskMapper.selectOne(any())).thenReturn(waiting);

        SessionMessageRequest request = textRequest("继续");
        request.setPermissionMode("read_only");

        SessionMessageData data = service.send(USER_ID, SESSION_ID, request);

        assertEquals("input", data.getAction());
        assertEquals(70L, data.getTaskId());
        assertEquals("danger_full_access", waiting.getPermissionMode());
        verify(taskService).replyInput(eq(USER_ID), eq(70L), any(TaskInputRequest.class));
        verify(taskService, never()).create(anyLong(), any());
    }

    @Test
    @DisplayName("已结束会话发新任务：未指定权限默认 workspace_write，不继承旧任务完全访问")
    void send_afterTerminalDangerTaskDefaultsWorkspaceWrite() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        Task done = task(70L, "done");
        done.setPermissionMode("danger_full_access");
        when(taskMapper.selectOne(any())).thenReturn(done);
        when(taskService.create(eq(USER_ID), any(TaskCreateRequest.class)))
                .thenReturn(new TaskCreateData(71L, "created", LocalDateTime.now()));
        when(taskMapper.selectById(71L)).thenReturn(task(71L, "created"));

        SessionMessageRequest request = textRequest("下一条");
        request.setCommandMode("goal");

        service.send(USER_ID, SESSION_ID, request);

        ArgumentCaptor<TaskCreateRequest> captor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).create(eq(USER_ID), captor.capture());
        assertEquals("workspace_write", captor.getValue().getPermissionMode());
    }

    @Test
    @DisplayName("新任务显式选择完全访问：仅本次请求下发 danger_full_access")
    void send_newTaskExplicitDangerPermissionPassedThrough() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(task(70L, "done"));
        when(taskService.create(eq(USER_ID), any(TaskCreateRequest.class)))
                .thenReturn(new TaskCreateData(72L, "created", LocalDateTime.now()));
        when(taskMapper.selectById(72L)).thenReturn(task(72L, "created"));

        SessionMessageRequest request = textRequest("完全访问一次");
        request.setCommandMode("goal");
        request.setPermissionMode("DANGER_FULL_ACCESS");

        service.send(USER_ID, SESSION_ID, request);

        ArgumentCaptor<TaskCreateRequest> captor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).create(eq(USER_ID), captor.capture());
        assertEquals("danger_full_access", captor.getValue().getPermissionMode());
    }

    @Test
    @DisplayName("新任务权限模式非法 → 40001，不创建任务")
    void send_newTaskInvalidPermissionRejected() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(task(70L, "done"));

        SessionMessageRequest request = textRequest("非法权限");
        request.setCommandMode("goal");
        request.setPermissionMode("root_everything");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskService, never()).create(anyLong(), any());
    }

    @Test
    @DisplayName("最新任务已终态 → 同会话新开任务，task_count +1")
    void send_afterTerminalTaskCreatesNew() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(task(70L, "done"));
        when(taskService.create(eq(USER_ID), any(TaskCreateRequest.class)))
                .thenReturn(new TaskCreateData(71L, "created", LocalDateTime.now()));
        when(taskMapper.selectById(71L)).thenReturn(task(71L, "created"));

        SessionMessageRequest request = textRequest("再来一次");
        request.setCommandMode("goal");

        SessionMessageData data = service.send(USER_ID, SESSION_ID, request);

        assertEquals("created", data.getAction());
        assertEquals(71L, data.getTaskId());
        verify(taskService).execute(USER_ID, 71L);

        ArgumentCaptor<Wrapper<Session>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(sessionMapper).update(isNull(), captor.capture());
        String sqlSet = sqlSet(captor.getValue());
        assertTrue(sqlSet.contains("task_count"));
        assertTrue(sqlSet.contains("last_task_id"));
        assertFalse(sqlSet.contains("message_count"));
    }

    @Test
    @DisplayName("last_task_id 指向子任务且已无顶层任务 → 50001")
    void send_anomalyLastTaskIsChild() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 90L));
        Task child = task(90L, "done");
        child.setParentTaskId(70L);
        when(taskMapper.selectById(90L)).thenReturn(child);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, textRequest("你好")));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }

    // ---------------------- 404 降级 ----------------------

    @Test
    @DisplayName("续写遇 Python 无挂起运行时 404 → 降级同会话新开并 execute")
    void send_replyInput404DegradesToNewTask() {
        Session session = session("active", 70L);
        when(sessionMapper.selectOne(any())).thenReturn(session);
        Task waiting = waitingInputTask(70L, "plan");
        waiting.setPermissionMode("danger_full_access");
        when(taskMapper.selectOne(any())).thenReturn(waiting);
        doThrow(new BusinessException(ResultCode.INTERNAL_ERROR,
                "调用 Python 失败：POST /api/v1/tasks/70/input 返回 HTTP 404"))
                .when(taskService).replyInput(eq(USER_ID), eq(70L), any(TaskInputRequest.class));
        when(taskService.create(eq(USER_ID), any(TaskCreateRequest.class)))
                .thenReturn(new TaskCreateData(80L, "created", LocalDateTime.now()));
        when(sessionMapper.selectById(SESSION_ID)).thenReturn(session);
        when(transactionManager.getTransaction(any())).thenReturn(new SimpleTransactionStatus());

        service.send(USER_ID, SESSION_ID, textRequest("继续"));

        ArgumentCaptor<TaskCreateRequest> createCaptor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).create(eq(USER_ID), createCaptor.capture());
        // 404 降级是新顶层任务：默认 workspace_write，不继承原任务 danger_full_access
        assertEquals("workspace_write", createCaptor.getValue().getPermissionMode());
        verify(taskService).execute(USER_ID, 80L);
    }

    @Test
    @DisplayName("续写遇非 404 错误 → 原样抛出，不降级")
    void send_replyInputOtherErrorPropagates() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(waitingInputTask(70L, "plan"));
        doThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "调用 Python 失败：连接超时"))
                .when(taskService).replyInput(eq(USER_ID), eq(70L), any(TaskInputRequest.class));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.send(USER_ID, SESSION_ID, textRequest("继续")));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(taskService, never()).create(anyLong(), any());
    }

    // ---------------------- user 消息开关 ----------------------

    @Test
    @DisplayName("write-user-message=false：不写 user 消息，也不累加 message_count")
    void send_writeUserMessageDisabled() {
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(waitingInputTask(70L, "plan"));

        service.send(USER_ID, SESSION_ID, textRequest("继续"));

        verify(conversationLogMapper, never()).insert(any(ConversationLog.class));
        ArgumentCaptor<Wrapper<Session>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(sessionMapper).update(isNull(), captor.capture());
        assertFalse(sqlSet(captor.getValue()).contains("message_count"));

        // 回滚开关下事件仍写，但只引用 tasks.input_text（message_id=null）
        org.mockito.ArgumentCaptor<com.verbot.event.service.EventStore.BusinessEvent> eventCaptor =
                org.mockito.ArgumentCaptor.forClass(com.verbot.event.service.EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        assertTrue(eventCaptor.getValue().payloadJson().contains("\"message_id\":null"));
        assertTrue(eventCaptor.getValue().payloadJson().contains("\"content_origin\":\"task_input_text\""));
        assertNull(eventCaptor.getValue().semanticKey());
    }

    @Test
    @DisplayName("write-user-message=true：写 user 消息、回填 task_id 并累加 message_count")
    void send_writeUserMessageEnabled() {
        SessionMessageServiceImpl enabled = new SessionMessageServiceImpl(sessionMapper, taskMapper,
                conversationLogMapper, taskService, transactionManager, eventStore, true,
                workspacePathGuard);
        when(sessionMapper.selectOne(any())).thenReturn(session("active", 70L));
        when(taskMapper.selectOne(any())).thenReturn(waitingInputTask(70L, "plan"));
        doAnswer(invocation -> {
            ConversationLog row = invocation.getArgument(0);
            row.setId(900L);
            return 1;
        }).when(conversationLogMapper).insert(any(ConversationLog.class));

        enabled.send(USER_ID, SESSION_ID, textRequest("继续"));

        ArgumentCaptor<ConversationLog> logCaptor = ArgumentCaptor.forClass(ConversationLog.class);
        verify(conversationLogMapper).insert(logCaptor.capture());
        ConversationLog written = logCaptor.getValue();
        assertEquals("user", written.getRole());
        assertEquals(SESSION_ID, written.getSessionId());
        assertEquals("继续", written.getContent());

        ArgumentCaptor<Wrapper<ConversationLog>> logUpdate = ArgumentCaptor.forClass(Wrapper.class);
        verify(conversationLogMapper).update(isNull(), logUpdate.capture());
        assertTrue(sqlSet(logUpdate.getValue()).contains("task_id"));

        ArgumentCaptor<Wrapper<Session>> sessionUpdate = ArgumentCaptor.forClass(Wrapper.class);
        verify(sessionMapper).update(isNull(), sessionUpdate.capture());
        assertTrue(sqlSet(sessionUpdate.getValue()).contains("message_count"));

        // WB-3b D6：事件只引用 message_id（900），不存正文
        org.mockito.ArgumentCaptor<com.verbot.event.service.EventStore.BusinessEvent> eventCaptor =
                org.mockito.ArgumentCaptor.forClass(com.verbot.event.service.EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        com.verbot.event.service.EventStore.BusinessEvent event = eventCaptor.getValue();
        assertEquals("message_user_submitted", event.eventType());
        assertEquals(70L, event.taskId());
        assertTrue(event.payloadJson().contains("\"message_id\":900"));
        assertTrue(event.payloadJson().contains("\"content_origin\":\"conversation_log\""));
        assertEquals("message:user:70:900", event.semanticKey());
    }

    // ---------------------- 辅助 ----------------------

    private SessionMessageRequest textRequest(String content) {
        SessionMessageRequest request = new SessionMessageRequest();
        request.setContent(content);
        request.setInputType("text");
        return request;
    }

    private Session session(String status, Long lastTaskId) {
        Session session = new Session();
        session.setSessionId(SESSION_ID);
        session.setUserId(USER_ID);
        session.setAgentId(5L);
        session.setWorkspacePath(tempWorkspace.toString());
        session.setTitle("会话 s-a");
        session.setStatus(status);
        session.setPinned(0);
        session.setLastTaskId(lastTaskId);
        session.setTaskCount(1);
        session.setMessageCount(2);
        session.setIsDeleted(0);
        session.setLastMessageAt(LocalDateTime.now());
        session.setCreatedAt(LocalDateTime.now());
        session.setUpdatedAt(LocalDateTime.now());
        return session;
    }

    private Task task(long id, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(USER_ID);
        task.setSessionId(SESSION_ID);
        task.setStatus(status);
        return task;
    }

    private Task waitingInputTask(long id, String commandMode) {
        Task task = task(id, "waiting_input");
        task.setCommandMode(commandMode);
        return task;
    }

    private static String sqlSet(Wrapper<?> wrapper) {
        return ((LambdaUpdateWrapper<?>) wrapper).getSqlSet();
    }
}