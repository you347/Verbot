package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.SubtaskDescriptorPayload;
import com.verbot.agent.client.dto.SupervisorTaskPayload;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.exception.PlanStateConflictException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.SubtaskSpec;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskSuperviseRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.TaskStepData;
import com.verbot.task.dto.response.TaskSuperviseData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.user.mapper.UserSettingMapper;
import com.verbot.workspace.service.WorkspacePathResolver;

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
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link TaskServiceImpl} 单元测试（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖 T4 卡动作 16：CRUD、越权（40401）、8 条上限、execute 下发请求体
 * （含 user_id 与 agent_config）、状态流转分支。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskServiceImplTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private com.verbot.model.mapper.ModelMapper modelMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private ObjectMapper objectMapper;
    /** 用户默认预算（无设置时返回 null，沿用请求值）。 */
    @Mock
    private UserSettingMapper userSettingMapper;
    /** 任务已用 token 汇总（未打桩时返回 0）。 */
    @Mock
    private JdbcTemplate jdbcTemplate;

    /** 任务级权限模式存储。 */
    @Mock
    private StringRedisTemplate stringRedisTemplate;
    @Mock
    private ValueOperations<String, String> valueOperations;

    /** 运行态真源（P5/V2）：派发前创建 task_runs。 */
    @Mock
    private TaskRunService taskRunService;

    /** 任务授权（P5/V3）：创建签发、派发/重试前校验。 */
    @Mock
    private TaskMandateService taskMandateService;

    /** 派发并发槽（P5/V5）：默认有槽，无槽场景单独打桩。 */
    @Mock
    private TaskDispatchLimiter taskDispatchLimiter;

    /** 阶段投影（P5/V6）：规则由 TaskStageServiceTest 覆盖，这里只验证填充。 */
    @Mock
    private TaskStageService taskStageService;

    /** 写事务边界（P5/R1）：纯单测无代理，直接实例化并复用同一批 mock。 */
    private TaskWriteTxService taskWriteTxService;

    private TaskServiceImpl service;

    /** V2-A2：真实存在的临时工作区（Windows 上 /tmp 不是绝对路径）。 */
    @TempDir
    Path tempWorkspace;

    private WorkspacePathGuard workspacePathGuard;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskStep.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, com.verbot.model.entity.Model.class);
    }

    @BeforeEach
    void setUp() {
        workspacePathGuard = new WorkspacePathGuard(List.of(tempWorkspace.toString()), List.of(),
                Path.of(System.getProperty("user.home")));
        taskWriteTxService = new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                taskDispatchLimiter, jdbcTemplate);
        service = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper,
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService,
                taskDispatchLimiter, taskStageService, taskWriteTxService, workspacePathGuard);
        TaskMandateService.Mandate mandate = new TaskMandateService.Mandate(
                900L, Map.of("workspace_path", tempWorkspace.toString()), "pv", null);
        lenient().when(taskMandateService.issue(any(Task.class))).thenReturn(mandate);
        lenient().when(taskMandateService.assertActive(anyLong())).thenReturn(mandate);
        lenient().when(taskDispatchLimiter.tryAcquire(anyLong(), anyLong())).thenReturn(true);
        lenient().when(stringRedisTemplate.opsForValue()).thenReturn(valueOperations);
        ReflectionTestUtils.setField(service, "stringRedisTemplate", stringRedisTemplate);
        ReflectionTestUtils.setField(service, "modelMapper", modelMapper);
    }

    private Agent agent(long id, long userId, long apiKeyId) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(userId);
        agent.setName("demo-agent");
        agent.setApiKeyId(apiKeyId);
        agent.setIsDeleted(false);
        return agent;
    }

    private Task task(long id, long userId, long agentId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setStatus(status);
        task.setCommandMode("goal");
        task.setInputText("帮我做一个演示");
        task.setWorkspacePath(tempWorkspace.toString());
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private TaskCreateRequest createRequest(long agentId) {
        TaskCreateRequest request = new TaskCreateRequest();
        request.setAgentId(agentId);
        request.setInputText("帮我做一个演示");
        request.setInputType("text");
        request.setCommandMode("goal");
        request.setWorkspacePath(tempWorkspace.toString());
        return request;
    }

    @Test
    @DisplayName("新建：合法请求 → 落库并返回 created")
    void create_valid() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId(100L);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        TaskCreateData data = service.create(1L, createRequest(5L));

        assertEquals(100L, data.getTaskId());
        assertEquals("created", data.getStatus());
        verify(taskMapper).insert(any(Task.class));
    }

    @Test
    @DisplayName("新建：显式传入 tokenBudget → 按请求落库（评测/API 契约）")
    void create_keepsExplicitTokenBudget() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        AtomicReference<Task> inserted = new AtomicReference<>();
        doAnswer(inv -> {
            Task t = inv.getArgument(0);
            t.setId(104L);
            inserted.set(t);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        TaskCreateRequest request = createRequest(5L);
        request.setTokenBudget(800);

        service.create(1L, request);

        assertEquals(800, inserted.get().getTokenBudget());
    }

    @Test
    @DisplayName("新建：未传 tokenBudget → 不设默认上限（保留 null）")
    void create_defaultsTokenBudgetToNull() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        AtomicReference<Task> inserted = new AtomicReference<>();
        doAnswer(inv -> {
            Task t = inv.getArgument(0);
            t.setId(105L);
            inserted.set(t);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        service.create(1L, createRequest(5L));

        assertNull(inserted.get().getTokenBudget());
    }

    @Test
    @DisplayName("新建：非法权限模式 → 40001，不落库")
    void create_invalidPermissionModeRejected() {
        TaskCreateRequest request = createRequest(5L);
        request.setPermissionMode("root");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(1L, request));

        assertEquals(40001, ex.getCode());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("新建：workspace_path 为空 → 默认工作区懒创建（默认根下时间戳目录），落库为 canonical")
    void create_blankWorkspaceLazilyCreatesDefault() throws Exception {
        Path defaultRoot = tempWorkspace.resolve("default-workspaces");
        WorkspacePathGuard defaultGuard = new WorkspacePathGuard(
                List.of(tempWorkspace.toString()), List.of(),
                Path.of(System.getProperty("user.home")));
        service.setWorkspacePathResolver(new WorkspacePathResolver(
                defaultGuard, null, tempWorkspace.toString(), defaultRoot));

        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        AtomicReference<Task> inserted = new AtomicReference<>();
        doAnswer(inv -> {
            Task t = inv.getArgument(0);
            t.setId(102L);
            inserted.set(t);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        TaskCreateRequest request = createRequest(5L);
        request.setWorkspacePath("   ");
        service.create(1L, request);

        Path created = Path.of(inserted.get().getWorkspacePath());
        assertTrue(Files.isDirectory(created), "默认工作区目录应真实创建");
        assertEquals(defaultRoot.toRealPath(), created.getParent());
        assertTrue(created.getFileName().toString().matches("\\d{8}-\\d{6}-[0-9a-z]{4}"),
                "默认工作区目录名应为 yyyyMMdd-HHmmss-xxxx，实际：" + created.getFileName());
    }

    @Test
    @DisplayName("新建：没传 session_id → 服务端生成 UUID，实体与响应一致")
    void create_generatesSessionIdWhenAbsent() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        AtomicReference<Task> inserted = new AtomicReference<>();
        doAnswer(inv -> {
            Task t = inv.getArgument(0);
            t.setId(101L);
            inserted.set(t);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        TaskCreateData data = service.create(1L, createRequest(5L));

        assertNotNull(data.getSessionId());
        assertEquals(36, data.getSessionId().length());
        assertEquals(data.getSessionId(), inserted.get().getSessionId());
    }

    @Test
    @DisplayName("新建：传了 session_id → 原样落到实体与响应（同一聊天区多轮共用）")
    void create_keepsGivenSessionId() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        // 会话归属校验返回 0（通过）
        when(taskMapper.selectCount(any())).thenReturn(0L, 0L);
        AtomicReference<Task> inserted = new AtomicReference<>();
        doAnswer(inv -> {
            Task t = inv.getArgument(0);
            t.setId(102L);
            inserted.set(t);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        TaskCreateRequest request = createRequest(5L);
        request.setSessionId("chat-abc");

        TaskCreateData data = service.create(1L, request);

        assertEquals("chat-abc", data.getSessionId());
        assertEquals("chat-abc", inserted.get().getSessionId());
    }

    @Test
    @DisplayName("新建：同会话已有未结束任务 → 40001，避免两个任务抢同一份 checkpoint")
    void create_rejectsBusySession() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        // 顺序：会话归属 0 通过；会话内查到 1 条未结束任务；配额 0 通过
        when(taskMapper.selectCount(any())).thenReturn(0L, 1L, 0L);

        TaskCreateRequest request = createRequest(5L);
        request.setSessionId("chat-busy");

        BusinessException ex = assertThrows(BusinessException.class, () -> service.create(1L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().contains("该会话有任务正在进行"));
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("新建：会话内任务都已结束 → 放行，且只按顶层任务判断占用")
    void create_allowsIdleSession() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L, 0L, 0L);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId(103L);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        TaskCreateRequest request = createRequest(5L);
        request.setSessionId("chat-idle");

        TaskCreateData data = service.create(1L, request);

        assertEquals(103L, data.getTaskId());
        ArgumentCaptor<Wrapper<Task>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskMapper, times(3)).selectCount(captor.capture());
        // 第 1、2 次是会话归属/占用检查，第 3 次是配额检查（锁 Agent 行后 COUNT）
        String sessionSql = captor.getAllValues().get(1).getSqlSegment();
        assertTrue(sessionSql.contains("session_id"));
        assertTrue(sessionSql.contains("parent_task_id"));
        String quotaSql = captor.getAllValues().get(2).getSqlSegment();
        assertTrue(quotaSql.contains("parent_task_id"));
    }

    @Test
    @DisplayName("新建：session_id 属于别的用户 → 40001，且不落库")
    void create_rejectsForeignSessionId() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        // 归属校验查到 1 条属于别人 → 立即拒绝
        when(taskMapper.selectCount(any())).thenReturn(1L);

        TaskCreateRequest request = createRequest(5L);
        request.setSessionId("chat-of-other-user");

        BusinessException ex = assertThrows(BusinessException.class, () -> service.create(1L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, org.mockito.Mockito.never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("列表：session_id 透传到列表项（侧栏靠它合并会话）")
    void list_carriesSessionId() {
        Task task = task(60L, 1L, 5L, "created");
        task.setSessionId("chat-xyz");
        when(taskMapper.selectCount(any())).thenReturn(1L);
        when(taskMapper.selectList(any())).thenReturn(List.of(task));

        PageResult<TaskListItem> page = service.list(1L, 1, 20, null, null);

        assertEquals("chat-xyz", page.getRecords().get(0).getSessionId());
    }

    @Test
    @DisplayName("列表：传 session_id 时按会话过滤（查询条件带上 session_id）")
    void list_filtersBySessionId() {
        Task task = task(61L, 1L, 5L, "created");
        task.setSessionId("chat-xyz");
        when(taskMapper.selectCount(any())).thenReturn(1L);
        when(taskMapper.selectList(any())).thenReturn(List.of(task));

        service.list(1L, 1, 20, null, null, "chat-xyz");

        ArgumentCaptor<Wrapper<Task>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskMapper).selectList(captor.capture());
        assertTrue(captor.getValue().getSqlSegment().contains("session_id"));
    }

    @Test
    @DisplayName("列表：parent_task_id 透传给列表项（前端据此折叠子任务）")
    void list_carriesParentTaskId() {
        Task child = task(62L, 1L, 5L, "done");
        child.setParentTaskId(60L);
        when(taskMapper.selectCount(any())).thenReturn(1L);
        when(taskMapper.selectList(any())).thenReturn(List.of(child));

        PageResult<TaskListItem> page = service.list(1L, 1, 20, null, null);

        assertEquals(60L, page.getRecords().get(0).getParentTaskId().longValue());
    }

    @Test
    @DisplayName("新建：单 Agent 活跃任务数达上限（8）→ 40001")
    void create_quotaExceeded() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(8L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(1L, createRequest(5L)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("新建：input_type 非法 → 40001")
    void create_invalidInputType() {
        TaskCreateRequest request = createRequest(5L);
        request.setInputType("fax");

        BusinessException ex = assertThrows(BusinessException.class, () -> service.create(1L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("预算功能已移除：更新接口忽略 tokenBudget（不落库、不报错）")
    void update_budgetIgnored() {
        Task stopped = task(80L, 1L, 5L, "error");
        stopped.setTokenBudget(100);
        when(taskMapper.selectOne(any())).thenReturn(stopped);
        when(taskStepMapper.selectList(any())).thenReturn(List.of());

        TaskUpdateRequest request = new TaskUpdateRequest();
        request.setTokenBudget(5000);

        service.updateTask(1L, 80L, request);

        verify(taskMapper, org.mockito.Mockito.never()).update(any(), any());
    }

    @Test
    @DisplayName("V2-A2 创建：非法 workspace → 40001，且不落任务/不签授权")
    void create_invalidWorkspaceRejectedBeforeWrites() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        TaskCreateRequest request = createRequest(5L);
        request.setWorkspacePath("relative/ws");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(1L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskMandateService, never()).issue(any(Task.class));
    }

    @Test
    @DisplayName("V2-A2 派发：旧任务 workspace 与 mandate 不一致 → 403，不建 run/不调 Python")
    void execute_workspaceMismatchRejectedBeforeDispatch() throws java.io.IOException {
        java.nio.file.Path other = java.nio.file.Files.createDirectories(
                tempWorkspace.resolve("other-ws"));
        Task task = task(49L, 1L, 5L, "created");
        task.setWorkspacePath(other.toString());
        when(taskMapper.selectOne(any())).thenReturn(task);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.execute(1L, 49L));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        verify(taskDispatchLimiter, never()).tryAcquire(anyLong(), anyLong());
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("V2-A2 派发：旧任务 workspace 不可用 → 40001，不建 run/不调 Python")
    void execute_invalidWorkspaceRejectedBeforeDispatch() {
        Task task = task(48L, 1L, 5L, "created");
        task.setWorkspacePath(tempWorkspace.resolve("missing-ws").toString());
        when(taskMapper.selectOne(any())).thenReturn(task);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.execute(1L, 48L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskDispatchLimiter, never()).tryAcquire(anyLong(), anyLong());
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("execute：下发请求体含 task_id/agent_id/user_id + agent_config")
    void execute_dispatchesPayload() {
        Task task = task(50L, 1L, 5L, "created");
        when(taskMapper.selectOne(any())).thenReturn(task);
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-XYZ");

        AgentConfigPayload config = new AgentConfigPayload();
        when(agentConfigAssembler.assemble(agent, apiKey, null)).thenReturn(config);
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("11111111-1111-1111-1111-111111111111");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);

        TaskActionData data = service.execute(1L, 50L);

        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        TaskExecutePayload payload = captor.getValue();
        assertEquals(50L, payload.getTaskId());
        assertNull(payload.getParentTaskId(), "顶层任务不得携带/伪造 parent_task_id");
        assertEquals(5L, payload.getAgentId());
        assertEquals(1L, payload.getUserId());
        assertSame(config, payload.getAgentConfig());
        assertEquals("sk-SECRET-XYZ", config.getApiKey(), "解密后的 Key 必须随配置下发给 Python");
        assertEquals("11111111-1111-1111-1111-111111111111", payload.getRunId());
        assertNotNull(payload.getMandate(), "下发请求必须携带 mandate");
        assertEquals(900L, payload.getMandate().getMandateId());
        assertEquals("executing", data.getStatus());
        verify(taskMapper).update(isNull(), any());
        verify(taskStepMapper).insert(any(TaskStep.class));
    }

    @Test
    @DisplayName("execute：智能体绑定模型时按模型归属 Key 派发（模型 + 解密 Key 下发）")
    void execute_usesAgentModelKey() {
        Task task = task(52L, 1L, 5L, "created");
        when(taskMapper.selectOne(any())).thenReturn(task);
        Agent agent = agent(5L, 1L, 7L);
        agent.setModelId(3L);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        com.verbot.model.entity.Model model = new com.verbot.model.entity.Model();
        model.setId(3L);
        model.setUserId(1L);
        model.setApiKeyId(8L);
        model.setProvider("deepseek");
        model.setModelName("deepseek-chat");
        model.setEnableThinking(true);
        model.setIsActive(true);
        when(modelMapper.selectOne(any())).thenReturn(model);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(8L);
        apiKey.setUserId(1L);
        apiKey.setAlias("ds-key");
        apiKey.setEncryptedKey("MODEL-CIPHER");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("MODEL-CIPHER")).thenReturn("sk-MODEL-XYZ");

        AgentConfigPayload config = new AgentConfigPayload();
        when(agentConfigAssembler.assemble(agent, apiKey, model)).thenReturn(config);
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("22222222-2222-2222-2222-222222222222");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);

        service.execute(1L, 52L);

        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        assertEquals("sk-MODEL-XYZ", captor.getValue().getAgentConfig().getApiKey());
        verify(agentConfigAssembler).assemble(agent, apiKey, model);
    }

    @Test
    @DisplayName("execute：任务级权限模式从 Redis 读取并随下发请求体发送")
    void execute_carriesTaskPermissionMode() {
        Task task = task(51L, 1L, 5L, "created");
        when(taskMapper.selectOne(any())).thenReturn(task);
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-XYZ");
        when(agentConfigAssembler.assemble(agent, apiKey, null)).thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("33333333-3333-3333-3333-333333333333");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);
        when(valueOperations.get("verbot:task:permission:51")).thenReturn("danger_full_access");

        service.execute(1L, 51L);

        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        assertEquals("danger_full_access", captor.getValue().getPermissionMode());
    }

    @Test
    @DisplayName("R-10J：子任务派发 → payload 携带 tasks.parent_task_id（父为已存在顶层任务）")
    void execute_childTaskCarriesParentTaskId() {
        Task task = task(52L, 1L, 5L, "created");
        task.setParentTaskId(50L);
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskMapper.selectById(50L)).thenReturn(task(50L, 1L, 5L, "executing"));
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-XYZ");
        when(agentConfigAssembler.assemble(agent, apiKey, null))
                .thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("22222222-2222-2222-2222-222222222222");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);

        service.execute(1L, 52L);

        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        assertEquals(52L, captor.getValue().getTaskId());
        assertEquals(50L, captor.getValue().getParentTaskId(),
                "parent_task_id 必须取自 tasks.parent_task_id，不得伪造");
    }

    @Test
    @DisplayName("R-10J：父任务不存在/已删除 → 40001 拒绝派发，不占槽/不调 Python")
    void execute_childTaskWithMissingParentRejected() {
        Task task = task(53L, 1L, 5L, "created");
        task.setParentTaskId(999L);
        when(taskMapper.selectOne(any())).thenReturn(task);
        // selectById(999L) 未打桩 → 父任务不存在

        BusinessException ex = assertThrows(BusinessException.class, () -> service.execute(1L, 53L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskDispatchLimiter, never()).tryAcquire(anyLong(), anyLong());
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("R1：execute 下发失败 → run 收口 error、并发槽归还、不写初始步骤")
    void execute_dispatchFailure_compensates() {
        Task task = task(51L, 1L, 5L, "created");
        when(taskMapper.selectOne(any())).thenReturn(task);
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-XYZ");
        when(agentConfigAssembler.assemble(any(), any(), any())).thenReturn(new AgentConfigPayload());
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        when(taskDispatchLimiter.tryAcquire(51L, 1L)).thenReturn(true);
        TaskRun run = new TaskRun();
        run.setRunId("run-dispatch-fail");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);
        doThrow(new RuntimeException("python down")).when(pythonInternalClient).executeTask(any());

        assertThrows(RuntimeException.class, () -> service.execute(1L, 51L));

        // 已提交的 run 必须由补偿收口（不能依赖事务回滚）
        verify(taskRunService).markEnded("run-dispatch-fail", "error", "error", "python down");
        verify(taskDispatchLimiter).release(51L);
        verify(taskStepMapper, never()).insert(any(TaskStep.class));

        // R1 顺序：建 run → 写 executing（事务提交）→ 才调 Python
        var order = inOrder(taskRunService, taskMapper, pythonInternalClient);
        order.verify(taskRunService).startRun(any(Task.class));
        order.verify(taskMapper).update(isNull(), any());
        order.verify(pythonInternalClient).executeTask(any());
    }

    @Test
    @DisplayName("execute：授权已撤销 → 403，且不创建 run、不下发 Python")
    void execute_revokedMandateRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "created"));
        when(taskMandateService.assertActive(50L)).thenThrow(
                new BusinessException(ResultCode.FORBIDDEN, "任务未授权或授权已撤销"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.execute(1L, 50L));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("execute：已在执行中 → 40001（防重复下发）")
    void execute_alreadyExecuting() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.execute(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("详情：访问他人任务 → 40401")
    void getDetail_notOwned() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.getDetail(1L, 999L));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("详情：步骤带回工具入参（对象）与执行结果 → L3 工具卡有真实数据")
    void getDetail_stepsCarryToolParams() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "done"));
        TaskStep step = new TaskStep();
        step.setId(9L);
        step.setTaskId(50L);
        step.setStepOrder(1);
        step.setDescription("搜索 PDF 文件");
        step.setToolUsed("file_search");
        step.setStatus("done");
        step.setDurationMs(120);
        step.setInputParams("{\"query\":\"*.pdf\"}");
        step.setOutputResult("找到 3 个文件");
        when(taskStepMapper.selectList(any())).thenReturn(List.of(step));
        when(objectMapper.readValue("{\"query\":\"*.pdf\"}", Object.class))
                .thenReturn(Map.of("query", "*.pdf"));

        TaskDetail detail = service.getDetail(1L, 50L);

        assertEquals(1, detail.getSteps().size());
        TaskStepData mapped = detail.getSteps().get(0);
        assertEquals(Map.of("query", "*.pdf"), mapped.getInputParams());
        assertEquals("找到 3 个文件", mapped.getOutputResult());
        assertEquals("file_search", mapped.getToolUsed());
    }

    @Test
    @DisplayName("工具入参：真实 Jackson 把 JSON 列反序列化成对象（不是转义字符串）")
    void getDetail_inputParamsParsedByRealJackson() {
        TaskServiceImpl real = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, new ObjectMapper(),
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService, taskDispatchLimiter,
                taskStageService, taskWriteTxService, workspacePathGuard);
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "done"));
        TaskStep step = new TaskStep();
        step.setId(9L);
        step.setStepOrder(1);
        step.setDescription("搜索 PDF 文件");
        step.setToolUsed("file_search");
        step.setStatus("done");
        step.setInputParams("{\"query\":\"*.pdf\",\"limit\":5}");
        step.setOutputResult("找到 3 个文件");
        when(taskStepMapper.selectList(any())).thenReturn(List.of(step));

        TaskStepData mapped = real.getDetail(1L, 50L).getSteps().get(0);

        assertInstanceOf(Map.class, mapped.getInputParams(), "入参应是 JSON 对象，而不是字符串");
        assertEquals(Map.of("query", "*.pdf", "limit", 5), mapped.getInputParams());
        assertEquals("找到 3 个文件", mapped.getOutputResult());
    }

    @Test
    @DisplayName("确认计划：confirmed=false → cancelled")
    void confirm_reject() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "planning"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(false);

        TaskActionData data = service.confirm(1L, 50L, request);

        assertEquals("cancelled", data.getStatus());
        verify(taskMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("确认计划：授权已撤销 → 403，且不恢复图；waiting_input 兜底收敛为 error")
    void confirm_revokedMandateRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMandateService.assertActive(50L)).thenThrow(
                new BusinessException(ResultCode.FORBIDDEN, "任务未授权或授权已撤销"));
        // P5/R2 兜底：授权仍是已撤销状态时顺手收敛（幂等）
        when(taskMandateService.findByTaskId(50L))
                .thenReturn(new TaskMandateService.Mandate(900L, Map.of(), "pv", LocalDateTime.now()));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(true);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 50L, request));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
        // 唯一一次 update 是兜底收敛（status=error），不是恢复图
        verify(taskMapper, times(1)).update(isNull(), any());
        verify(taskMandateService).writeEvent(eq(50L), eq("revoked_converged"), any());
    }

    @Test
    @DisplayName("重试：非 error 状态 → 40001")
    void retry_nonErrorRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "created"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.retry(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("重试：error 状态 → retry_count+1 并重新下发")
    void retry_errorRedispatches() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(0);
        when(taskMapper.selectOne(any())).thenReturn(task);
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);
        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("ENC");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("ENC")).thenReturn("sk-XYZ");
        when(agentConfigAssembler.assemble(agent, apiKey, null)).thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("22222222-2222-2222-2222-222222222222");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);

        TaskRetryData data = service.retry(1L, 50L);

        assertEquals(1, data.getRetryCount());
        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).executeTask(any());
    }

    @Test
    @DisplayName("重试：授权已撤销 → 重新签发原授权后正常下发（撤销后的恢复出口）")
    void retry_revokedMandateReissuesAndRedispatches() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(0);
        when(taskMapper.selectOne(any())).thenReturn(task);
        stubSuccessfulDispatch();

        TaskRetryData data = service.retry(1L, 50L);

        assertEquals("executing", data.getStatus());
        // P5/R2：撤销后显式重试先复位 revoked_at（reissue），不再一律 403
        verify(taskMandateService).reissue(1L, 50L);
        verify(pythonInternalClient).executeTask(any());
    }

    @Test
    @DisplayName("重试：从未授权（无 Mandate）→ 仍 403，不更新 retryCount/status、不下发")
    void retry_withoutMandateStillForbidden() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(0);
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskMandateService.reissue(1L, 50L)).thenThrow(
                new BusinessException(ResultCode.FORBIDDEN, "任务未授权或授权已撤销"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.retry(1L, 50L));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        verify(taskMapper, never()).update(any(), any());
        verify(pythonInternalClient, never()).executeTask(any());
    }

    // ------------------------------------------------------------------
    // V6-J2：person/recovery 复用 retry（前端「重新执行」）
    // ------------------------------------------------------------------

    @Test
    @DisplayName("重试：executing + person/recovery + 无 active run + 有槽 → retryCount+1、先 retrying 再 executing")
    void retry_personRecoveryWithoutActiveRunRedispatches() {
        Task task = task(50L, 1L, 5L, "executing");
        task.setRetryCount(1);
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStageService.derive(task)).thenReturn(TaskStageService.STAGE_PERSON_RECOVERY);
        stubSuccessfulDispatch();

        TaskRetryData data = service.retry(1L, 50L);

        assertEquals(2, data.getRetryCount());
        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).executeTask(any());
        @SuppressWarnings("unchecked")
        ArgumentCaptor<LambdaUpdateWrapper<Task>> captor = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(taskMapper, times(2)).update(isNull(), captor.capture());
        List<LambdaUpdateWrapper<Task>> updates = captor.getAllValues();
        assertTrue(updates.get(0).getParamNameValuePairs().containsValue("retrying"));
        assertTrue(updates.get(0).getParamNameValuePairs().containsValue(2));
        assertTrue(updates.get(1).getParamNameValuePairs().containsValue("executing"));
    }

    @Test
    @DisplayName("重试：executing + person/recovery 但仍有 active run → 拒绝，等看门狗收口")
    void retry_personRecoveryWithActiveRunRejected() {
        Task task = task(50L, 1L, 5L, "executing");
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStageService.derive(task)).thenReturn(TaskStageService.STAGE_PERSON_RECOVERY);
        TaskRun active = new TaskRun();
        active.setRunId("55555555-5555-5555-5555-555555555555");
        active.setTaskId(50L);
        active.setState("running");
        when(taskRunService.findActiveRun(50L)).thenReturn(active);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.retry(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().contains("进行中的运行"));
        verify(taskMapper, never()).update(any(), any());
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("重试：waiting_input + person/answer → 拒绝（等人不是可恢复态）")
    void retry_personAnswerRejected() {
        Task task = task(50L, 1L, 5L, "waiting_input");
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStageService.derive(task)).thenReturn(TaskStageService.STAGE_PERSON_ANSWER);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.retry(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, never()).update(any(), any());
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("重试：done + ended → 拒绝（终态不可重跑）")
    void retry_doneRejected() {
        Task task = task(50L, 1L, 5L, "done");
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStageService.derive(task)).thenReturn(TaskStageService.STAGE_ENDED);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.retry(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, never()).update(any(), any());
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("重试：error + ended → 仍允许（保留原行为）")
    void retry_errorStillAllowedEvenWhenStageEnded() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(0);
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStageService.derive(task)).thenReturn(TaskStageService.STAGE_ENDED);
        stubSuccessfulDispatch();

        TaskRetryData data = service.retry(1L, 50L);

        assertEquals(1, data.getRetryCount());
        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).executeTask(any());
    }

    /** 重试成功路径的派发依赖（Agent/Key/槽/run/步骤）。 */
    private void stubSuccessfulDispatch() {
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);
        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("ENC");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("ENC")).thenReturn("sk-XYZ");
        when(agentConfigAssembler.assemble(agent, apiKey, null)).thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("66666666-6666-6666-6666-666666666666");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);
    }

    @Test
    @DisplayName("execute：无并发槽 → 不建 run、不调 Python、写 queued、状态保持 created")
    void execute_noSlotQueuesWithoutDispatch() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "created"));
        when(taskDispatchLimiter.tryAcquire(50L, 1L)).thenReturn(false);

        TaskActionData data = service.execute(1L, 50L);

        assertEquals("created", data.getStatus());
        assertEquals("已进入排队", data.getMessage());
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).executeTask(any());
        verify(taskMapper, never()).update(any(), any());
        verify(taskRunService).recordQueued(50L, "{\"reason\":\"no_slot\"}");
    }

    @Test
    @DisplayName("重试：无并发槽 → 不改 retryCount/status、不调 Python、返回 error + queued")
    void retry_noSlotKeepsErrorAndQueues() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(2);
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskDispatchLimiter.tryAcquire(50L, 1L)).thenReturn(false);

        TaskRetryData data = service.retry(1L, 50L);

        assertEquals("error", data.getStatus());
        assertEquals(2, data.getRetryCount());
        assertEquals("已进入排队", data.getMessage());
        verify(taskMapper, never()).update(any(), any());
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).executeTask(any());
        verify(taskRunService).recordQueued(50L, "{\"retry\":true}");
    }

    @Test
    @DisplayName("停止：存在 active run → markEnded(cancelled) 立即释放槽，不只改 tasks.status")
    void stop_closesActiveRun() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        TaskRun active = new TaskRun();
        active.setRunId("33333333-3333-3333-3333-333333333333");
        active.setTaskId(50L);
        active.setState("running");
        when(taskRunService.findActiveRun(50L)).thenReturn(active);
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.stop(1L, 50L);

        verify(taskRunService).markEnded("33333333-3333-3333-3333-333333333333", "cancelled", null, "用户停止任务");
    }

    @Test
    @DisplayName("删除（B2）：未终态任务收口 active run 并归还槽位，同时 best-effort 停止 Python")
    void deleteTask_closesActiveRunAndStopsPython() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        TaskRun active = new TaskRun();
        active.setRunId("44444444-4444-4444-4444-444444444444");
        active.setTaskId(50L);
        active.setState("running");
        when(taskRunService.findActiveRun(50L)).thenReturn(active);
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.deleteTask(1L, 50L);

        verify(pythonInternalClient).stopTask(eq(50L), any());
        verify(taskRunService).markEnded("44444444-4444-4444-4444-444444444444",
                "cancelled", null, "任务已删除，执行中止");
    }

    @Test
    @DisplayName("删除（B2）：终态任务不调 Python、不收口 run")
    void deleteTask_terminalTaskSkipsStopAndRun() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "done"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.deleteTask(1L, 50L);

        verify(pythonInternalClient, never()).stopTask(anyLong(), any());
        verify(taskRunService, never()).markEnded(anyString(), anyString(), any(), any());
    }

    @Test
    @DisplayName("删除（B2）：Python 停止失败不影响软删除与 run 收口")
    void deleteTask_pythonStopFailureStillDeletes() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        doThrow(new RuntimeException("404")).when(pythonInternalClient).stopTask(eq(50L), any());
        TaskRun active = new TaskRun();
        active.setRunId("55555555-5555-5555-5555-555555555555");
        active.setTaskId(50L);
        when(taskRunService.findActiveRun(50L)).thenReturn(active);
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.deleteTask(1L, 50L);

        // 软删除 + 状态收敛各一次
        verify(taskMapper, times(2)).update(isNull(), any());
        verify(taskRunService).markEnded("55555555-5555-5555-5555-555555555555",
                "cancelled", null, "任务已删除，执行中止");
    }

    @Test
    @DisplayName("删除（B2）：并发下删除已生效（条件更新 0 行）→ 不重复收口")
    void deleteTask_concurrentlyDeletedSkipsConvergence() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        when(taskMapper.update(isNull(), any())).thenReturn(0);

        service.deleteTask(1L, 50L);

        verify(taskRunService, never()).findActiveRun(anyLong());
        verify(taskRunService, never()).markEnded(anyString(), anyString(), any(), any());
    }

    @Test
    @DisplayName("输入回复（D56 续跑原任务）：不申请额外并发槽")
    void replyInput_doesNotAcquireSlot() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        service.replyInput(1L, 50L, request);

        verify(taskDispatchLimiter, never()).tryAcquire(anyLong(), anyLong());
        verify(pythonInternalClient).submitTaskInput(eq(50L), any());
    }

    @Test
    @DisplayName("排队补位（重试）：无槽 → 保持 error、retryCount 不变、不调 Python（下一轮仍可被扫到）")
    void dispatchQueuedRetry_noSlotKeepsError() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(2);
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskDispatchLimiter.tryAcquire(50L, 1L)).thenReturn(false);

        boolean dispatched = service.dispatchQueuedTask(50L);

        assertFalse(dispatched);
        assertEquals("error", task.getStatus());
        assertEquals(2, task.getRetryCount());
        verify(taskMapper, never()).update(any(), any());
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).executeTask(any());
    }

    @Test
    @DisplayName("排队补位（重试）：有槽 → retryCount+1、先 retrying 再 executing、调 Python")
    void dispatchQueuedRetry_withSlotDispatches() {
        Task task = task(50L, 1L, 5L, "error");
        task.setRetryCount(2);
        when(taskMapper.selectOne(any())).thenReturn(task);
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);
        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("ENC");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("ENC")).thenReturn("sk-XYZ");
        when(agentConfigAssembler.assemble(agent, apiKey, null)).thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskRun run = new TaskRun();
        run.setRunId("44444444-4444-4444-4444-444444444444");
        when(taskRunService.startRun(any(Task.class))).thenReturn(run);

        boolean dispatched = service.dispatchQueuedTask(50L);

        assertTrue(dispatched);
        assertEquals(3, task.getRetryCount());
        verify(pythonInternalClient).executeTask(any());
        // 状态推进顺序：先写 retrying（retry_count+1），再写 executing
        @SuppressWarnings("unchecked")
        ArgumentCaptor<LambdaUpdateWrapper<Task>> captor = ArgumentCaptor.forClass(LambdaUpdateWrapper.class);
        verify(taskMapper, times(2)).update(isNull(), captor.capture());
        List<LambdaUpdateWrapper<Task>> updates = captor.getAllValues();
        assertTrue(updates.get(0).getSqlSet().contains("retry_count"));
        assertTrue(updates.get(0).getParamNameValuePairs().containsValue("retrying"));
        assertTrue(updates.get(0).getParamNameValuePairs().containsValue(3));
        assertTrue(updates.get(1).getParamNameValuePairs().containsValue("executing"));
    }

    // ------------------------------------------------------------------
    // V3-P：撤销后 best-effort 通知 Python（T0-3b：通知 + 安全点重校验，不硬停）
    // ------------------------------------------------------------------

    @Test
    @DisplayName("撤销授权：事务提交后通知 Python")
    void revokeMandate_notifiesPython() {
        LocalDateTime revokedAt = LocalDateTime.now();
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "created"));
        when(taskMandateService.revoke(1L, 50L, "安全策略")).thenReturn(revokedAt);

        TaskService.MandateRevokeResult result = service.revokeMandate(1L, 50L, "安全策略");

        assertEquals(50L, result.taskId());
        assertEquals(revokedAt, result.revokedAt());
        verify(pythonInternalClient).notifyMandateRevoked(50L, "安全策略");
    }

    @Test
    @DisplayName("撤销授权：Python 通知失败只 WARN，撤销仍成功返回")
    void revokeMandate_notifyFailureDoesNotFailRevoke() {
        LocalDateTime revokedAt = LocalDateTime.now();
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "created"));
        when(taskMandateService.revoke(1L, 50L, null)).thenReturn(revokedAt);
        doThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "Python 不可达"))
                .when(pythonInternalClient).notifyMandateRevoked(50L, null);

        TaskService.MandateRevokeResult result = service.revokeMandate(1L, 50L, null);

        assertEquals(50L, result.taskId());
        assertEquals(revokedAt, result.revokedAt());
        verify(taskMandateService).revoke(1L, 50L, null);
    }

    @Test
    @DisplayName("撤销授权：幂等重撤（已撤销）仍发通知")
    void revokeMandate_idempotentStillNotifies() {
        LocalDateTime firstRevokedAt = LocalDateTime.now().minusMinutes(5);
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "created"));
        when(taskMandateService.revoke(1L, 50L, null)).thenReturn(firstRevokedAt);

        service.revokeMandate(1L, 50L, null);
        service.revokeMandate(1L, 50L, null);

        verify(pythonInternalClient, times(2)).notifyMandateRevoked(50L, null);
    }

    // ------------------------------------------------------------------
    // V3-P / P5-R2：撤销后的任务出口（立即收敛 / 交看门狗 / 释放 Python 挂起上下文）
    // ------------------------------------------------------------------

    @Test
    @DisplayName("撤销授权：waiting_input 立即收敛 error 并释放 Python 挂起上下文")
    void revokeMandate_waitingInputConvergesAndReleasesPython() {
        LocalDateTime revokedAt = LocalDateTime.now();
        when(taskMandateService.revoke(1L, 50L, "安全策略")).thenReturn(revokedAt);
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        TaskRun active = new TaskRun();
        active.setRunId("77777777-7777-7777-7777-777777777777");
        active.setTaskId(50L);
        active.setState("running");
        when(taskRunService.findActiveRun(50L)).thenReturn(active);
        when(taskMandateService.findByTaskId(50L))
                .thenReturn(new TaskMandateService.Mandate(900L, Map.of(), "pv", revokedAt));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.revokeMandate(1L, 50L, "安全策略");

        // 收敛：status=error + 收口 active run + 写收敛事件
        verify(taskMapper, times(1)).update(isNull(), any());
        verify(taskRunService).markEnded("77777777-7777-7777-7777-777777777777",
                "revoked", "error", TaskMandateService.REVOKED_MESSAGE);
        verify(taskMandateService).writeEvent(eq(50L), eq("revoked_converged"), any());
        // 释放 Python 内存态，否则 /retry 会被「任务已在运行中」拒绝
        verify(pythonInternalClient).stopTask(eq(50L), any());
        // 撤销通知仍照发
        verify(pythonInternalClient).notifyMandateRevoked(50L, "安全策略");
    }

    @Test
    @DisplayName("撤销授权：executing 且有 active run → 不立即收敛，交给 Python 安全点/看门狗")
    void revokeMandate_executingWithActiveRunLeavesToWatchdog() {
        LocalDateTime revokedAt = LocalDateTime.now();
        when(taskMandateService.revoke(1L, 50L, null)).thenReturn(revokedAt);
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        TaskRun active = new TaskRun();
        active.setRunId("88888888-8888-8888-8888-888888888888");
        active.setTaskId(50L);
        active.setState("running");
        when(taskRunService.findActiveRun(50L)).thenReturn(active);

        service.revokeMandate(1L, 50L, null);

        verify(taskMapper, never()).update(any(), any());
        verify(taskRunService, never()).markEnded(any(), any(), any(), any());
        verify(pythonInternalClient, never()).stopTask(anyLong(), any());
        verify(pythonInternalClient).notifyMandateRevoked(50L, null);
    }

    @Test
    @DisplayName("撤销授权：executing 但无 active run（Python 未运行）→ 立即收敛 error")
    void revokeMandate_executingWithoutActiveRunConverges() {
        LocalDateTime revokedAt = LocalDateTime.now();
        when(taskMandateService.revoke(1L, 50L, null)).thenReturn(revokedAt);
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        when(taskRunService.findActiveRun(50L)).thenReturn(null);
        when(taskMandateService.findByTaskId(50L))
                .thenReturn(new TaskMandateService.Mandate(900L, Map.of(), "pv", revokedAt));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        service.revokeMandate(1L, 50L, null);

        verify(taskMapper, times(1)).update(isNull(), any());
        // 无挂起图可释放，不应调用 stopTask
        verify(pythonInternalClient, never()).stopTask(anyLong(), any());
        verify(pythonInternalClient).notifyMandateRevoked(50L, null);
    }

    @Test
    @DisplayName("输入回复：非 waiting_input 状态 → 40001")
    void replyInput_wrongState() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.replyInput(1L, 50L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("输入回复：waiting_input → 转调 Python 并回到 executing")
    void replyInput_dispatches() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        TaskActionData data = service.replyInput(1L, 50L, request);

        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).submitTaskInput(eq(50L), any());
    }

    @Test
    @DisplayName("输入回复：授权已撤销 → 403，不调 Python；waiting_input 兜底收敛为 error")
    void replyInput_revokedMandateRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMandateService.assertActive(50L)).thenThrow(
                new BusinessException(ResultCode.FORBIDDEN, "任务未授权或授权已撤销"));
        when(taskMandateService.findByTaskId(50L))
                .thenReturn(new TaskMandateService.Mandate(900L, Map.of(), "pv", LocalDateTime.now()));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.replyInput(1L, 50L, request));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
        // 唯一一次 update 是兜底收敛（status=error），不是推进 executing
        verify(taskMapper, times(1)).update(isNull(), any());
        verify(taskMandateService).writeEvent(eq(50L), eq("revoked_converged"), any());
    }

    @Test
    @DisplayName("编排：每个子任务落库后都签发 Mandate（Python 执行前校验），父任务流程不变")
    void supervise_issuesMandateForEachSubtask() {
        Task parent = task(70L, 1L, 5L, "created");
        parent.setSessionId("chat-supervise");
        parent.setWorkspacePath(tempWorkspace.toString());
        when(taskMapper.selectOne(any())).thenReturn(parent);
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        AtomicInteger seq = new AtomicInteger(200);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId((long) seq.incrementAndGet());
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        stubsSuperviseRunIds();

        SubtaskSpec first = new SubtaskSpec();
        first.setAgentId(5L);
        first.setDescription("子任务一");
        SubtaskSpec second = new SubtaskSpec();
        second.setAgentId(5L);
        second.setDescription("子任务二");
        TaskSuperviseRequest request = new TaskSuperviseRequest();
        request.setSubtasks(List.of(first, second));

        TaskSuperviseData data = service.supervise(1L, 70L, request);

        assertEquals("executing", data.getStatus());
        assertEquals(2, data.getSubtasks().size());
        ArgumentCaptor<Task> captor = ArgumentCaptor.forClass(Task.class);
        verify(taskMandateService, times(2)).issue(captor.capture());
        assertEquals(List.of(201L, 202L),
                captor.getAllValues().stream().map(Task::getId).toList());
        verify(pythonInternalClient).runSupervisor(any());
        verify(taskMapper).update(isNull(), any());
    }

    /** D4：run_id 与 task_id 一一对应，便于断言父子 run 未串号。 */
    private void stubsSuperviseRunIds() {
        when(taskRunService.startRun(any(Task.class))).thenAnswer(inv -> {
            Task task = inv.getArgument(0);
            TaskRun run = new TaskRun();
            run.setTaskId(task.getId());
            run.setRunId("run-" + task.getId());
            return run;
        });
    }

    @Test
    @DisplayName("编排：父任务与每个子任务各建 run，payload/descriptor 均携带对应 run_id")
    void supervise_startsRunForParentAndEachSubtask() {
        Task parent = task(70L, 1L, 5L, "created");
        parent.setSessionId("chat-supervise-run");
        parent.setWorkspacePath(tempWorkspace.toString());
        when(taskMapper.selectOne(any())).thenReturn(parent);
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        AtomicInteger seq = new AtomicInteger(200);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId((long) seq.incrementAndGet());
            return 1;
        }).when(taskMapper).insert(any(Task.class));
        stubsSuperviseRunIds();

        SubtaskSpec first = new SubtaskSpec();
        first.setAgentId(5L);
        first.setDescription("子任务一");
        SubtaskSpec second = new SubtaskSpec();
        second.setAgentId(5L);
        second.setDescription("子任务二");
        TaskSuperviseRequest request = new TaskSuperviseRequest();
        request.setSubtasks(List.of(first, second));

        service.supervise(1L, 70L, request);

        // 父 + 2 个子任务各一次 startRun
        verify(taskRunService, times(3)).startRun(any(Task.class));
        ArgumentCaptor<SupervisorTaskPayload> captor =
                ArgumentCaptor.forClass(SupervisorTaskPayload.class);
        verify(pythonInternalClient).runSupervisor(captor.capture());
        SupervisorTaskPayload payload = captor.getValue();
        assertEquals("run-70", payload.getRunId());
        List<SubtaskDescriptorPayload> descriptors = payload.getSubtasks();
        assertEquals(2, descriptors.size());
        for (SubtaskDescriptorPayload descriptor : descriptors) {
            assertNotNull(descriptor.getRunId());
            assertEquals("run-" + descriptor.getTaskId(), descriptor.getRunId());
        }
    }

    @Test
    @DisplayName("编排：下发失败时父子 run 全部收口 error，父任务置 error")
    void supervise_dispatchFailure_endsAllRuns() {
        Task parent = task(70L, 1L, 5L, "created");
        parent.setSessionId("chat-supervise-fail");
        parent.setWorkspacePath(tempWorkspace.toString());
        when(taskMapper.selectOne(any())).thenReturn(parent);
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        AtomicInteger seq = new AtomicInteger(300);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId((long) seq.incrementAndGet());
            return 1;
        }).when(taskMapper).insert(any(Task.class));
        stubsSuperviseRunIds();
        doThrow(new RuntimeException("python down"))
                .when(pythonInternalClient).runSupervisor(any());

        SubtaskSpec only = new SubtaskSpec();
        only.setAgentId(5L);
        only.setDescription("子任务一");
        TaskSuperviseRequest request = new TaskSuperviseRequest();
        request.setSubtasks(List.of(only));

        assertThrows(RuntimeException.class, () -> service.supervise(1L, 70L, request));

        verify(taskRunService).markEnded("run-70", "error", "error", "supervisor dispatch failed");
        verify(taskRunService).markEnded("run-301", "error", "error", "supervisor dispatch failed");
        // executing → error
        verify(taskMapper, times(2)).update(isNull(), any());
    }

    @Test
    @DisplayName("R1：子任务 Agent 校验失败发生在写库前 —— tasks/task_runs/task_mandates 均无残留")
    void supervise_resolveAgentFailure_writesNothing() {
        Task parent = task(70L, 1L, 5L, "created");
        parent.setSessionId("chat-supervise-invalid");
        parent.setWorkspacePath(tempWorkspace.toString());
        when(taskMapper.selectOne(any())).thenReturn(parent);
        // 子任务指定的 Agent 不属于当前用户（或不存在）
        when(agentMapper.selectOne(any())).thenReturn(null);

        SubtaskSpec spec = new SubtaskSpec();
        spec.setAgentId(999L);
        spec.setDescription("越权子任务");
        TaskSuperviseRequest request = new TaskSuperviseRequest();
        request.setSubtasks(List.of(spec));

        assertThrows(BusinessException.class, () -> service.supervise(1L, 70L, request));

        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskMandateService, never()).issue(any(Task.class));
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(pythonInternalClient, never()).runSupervisor(any());
    }

    @Test
    @DisplayName("B1：并发槽已满 → 编排在写库前失败，不落子任务/不建 run/不误释放他人槽")
    void supervise_noSlot_rejectedBeforeAnyWrite() {
        Task parent = task(70L, 1L, 5L, "created");
        parent.setSessionId("chat-supervise-no-slot");
        parent.setWorkspacePath(tempWorkspace.toString());
        when(taskMapper.selectOne(any())).thenReturn(parent);
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskDispatchLimiter.isHeld(70L)).thenReturn(false);
        when(taskDispatchLimiter.tryAcquire(70L, 1L)).thenReturn(false);

        SubtaskSpec spec = new SubtaskSpec();
        spec.setAgentId(5L);
        spec.setDescription("子任务一");
        TaskSuperviseRequest request = new TaskSuperviseRequest();
        request.setSubtasks(List.of(spec));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.supervise(1L, 70L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        // 槽位在写任何行之前申请：失败即整单不做
        verify(taskRunService, never()).startRun(any(Task.class));
        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskMandateService, never()).issue(any(Task.class));
        verify(pythonInternalClient, never()).runSupervisor(any());
        // 本次未占槽，因此不能释放（否则会扣掉别的 active run 的许可）
        verify(taskDispatchLimiter, never()).release(70L);
    }

    // ------------------------------------------------------------------
    // T32：计划步骤可编辑（PUT plan-steps / confirm.modified_steps）
    // ------------------------------------------------------------------

    @Test
    @DisplayName("修改计划：order 重排 1..N、工具缺省 none、整体落库")
    void updatePlanSteps_renumbersAndPersists() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "planning"));
        when(objectMapper.writeValueAsString(any())).thenReturn("[{\"order\":1}]");
        // R-02：计划落库带 plan_version 条件更新，命中才返回成功
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        List<TaskPlanStep> steps = List.of(
                new TaskPlanStep(null, "  第一步  ", null),
                new TaskPlanStep(99, "第二步", "shell_exec"));

        TaskPlanStepsData data = service.updatePlanSteps(1L, 60L, steps);

        assertEquals(60L, data.taskId());
        assertEquals(1, data.planSteps().get(0).order());
        assertEquals("第一步", data.planSteps().get(0).description());
        assertEquals("none", data.planSteps().get(0).tool());
        assertEquals(2, data.planSteps().get(1).order());
        assertEquals("shell_exec", data.planSteps().get(1).tool());
        verify(taskMapper).update(isNull(), any());
        verify(objectMapper).writeValueAsString(any());
    }

    @Test
    @DisplayName("修改计划：waiting_input（plan_review 挂起态）允许编辑")
    void updatePlanSteps_allowsWaitingInput() {
        when(taskMapper.selectOne(any())).thenReturn(task(61L, 1L, 5L, "waiting_input"));
        when(objectMapper.writeValueAsString(any())).thenReturn("[{\"order\":1}]");
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        TaskPlanStepsData data = service.updatePlanSteps(1L, 61L,
                List.of(new TaskPlanStep(null, "挂起态修改", "none")));

        assertEquals(61L, data.taskId());
        assertEquals(1, data.planSteps().get(0).order());
        assertEquals("挂起态修改", data.planSteps().get(0).description());
        verify(taskMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("修改计划：executing → 专用冲突异常（HTTP 409），不落库")
    void updatePlanSteps_rejectsExecuting() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "executing"));

        PlanStateConflictException ex = assertThrows(PlanStateConflictException.class,
                () -> service.updatePlanSteps(1L, 60L,
                        List.of(new TaskPlanStep(null, "一步", "none"))));

        assertNotNull(ex);
        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("修改计划：空数组 → 40001")
    void updatePlanSteps_rejectsEmpty() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "planning"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.updatePlanSteps(1L, 60L, List.of()));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("修改计划：空描述 → 40001")
    void updatePlanSteps_rejectsBlankDescription() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "planning"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.updatePlanSteps(1L, 60L,
                        List.of(new TaskPlanStep(null, "   ", "none"))));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("确认计划：带 modified_steps 先落库再续跑")
    void confirm_withModifiedStepsPersistsThenResumes() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "waiting_input"));
        when(objectMapper.writeValueAsString(any())).thenReturn("[{\"order\":1}]");
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(true);
        request.setModifiedSteps(List.of(new TaskPlanStep(null, "改后的步骤", "none")));

        TaskActionData data = service.confirm(1L, 60L, request);

        assertEquals("executing", data.getStatus());
        verify(objectMapper).writeValueAsString(any());
        verify(pythonInternalClient).submitTaskInput(eq(60L), any());
    }

    @Test
    @DisplayName("确认计划：不带 modified_steps → 行为不变（不写计划）")
    void confirm_withoutModifiedStepsDoesNotWritePlan() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "waiting_input"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(true);

        TaskActionData data = service.confirm(1L, 60L, request);

        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).submitTaskInput(eq(60L), any());
        verify(objectMapper, never()).writeValueAsString(any());
    }

    @Test
    @DisplayName("确认计划：取消时带 modified_steps → 40001，不调 Python stop")
    void confirm_cancelWithModifiedStepsRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "waiting_input"));
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(false);
        request.setModifiedSteps(List.of(new TaskPlanStep(null, "改后的步骤", "none")));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 60L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("停止：已完成（done）→ 40001，不调 Python、不写库")
    void stop_completedRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "done"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.stop(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).stopTask(anyLong(), any());
        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("停止：读后状态被并发推进为终态 → 40001，不收口 run、不重复写库")
    void stop_raceToTerminalRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        when(taskMapper.update(isNull(), any())).thenReturn(0);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.stop(1L, 50L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskRunService, never()).markEnded(anyString(), anyString(), any(), anyString());
    }

    @Test
    @DisplayName("确认计划：已完成（done）→ 40001，不调 Python、不写库")
    void confirm_terminalRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "done"));
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(true);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 50L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("确认计划：条件更新未命中（并发回调改状态）→ 40001，不覆盖终态")
    void confirm_casConflictRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMapper.update(isNull(), any())).thenReturn(0);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(true);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 50L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("输入回复：已取消（cancelled）→ 40001，不调 Python、不写库")
    void replyInput_cancelledRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "cancelled"));
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.replyInput(1L, 50L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("输入回复：CAS 未命中（状态已变化）→ 40001，不调 Python")
    void replyInput_casConflictRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMapper.update(isNull(), any())).thenReturn(0);
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.replyInput(1L, 50L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
    }

    @Test
    @DisplayName("输入回复：Python 续跑失败 → 状态退回 waiting_input 并原样抛出")
    void replyInput_pythonFailureReverts() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "waiting_input"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        doThrow(new IllegalStateException("python down"))
                .when(pythonInternalClient).submitTaskInput(eq(50L), any());
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        assertThrows(IllegalStateException.class,
                () -> service.replyInput(1L, 50L, request));

        // 第一次推进 executing，第二次退回 waiting_input
        verify(taskMapper, times(2)).update(isNull(), any());
    }

    @Test
    @DisplayName("AA-18 暂停：Python 接受后才把 executing 推进到 paused")
    void pause_executingCallsPythonAndSetsPaused() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        TaskActionData data = service.pause(1L, 50L);

        assertEquals("paused", data.getStatus());
        verify(pythonInternalClient).pauseTask(50L);
        verify(taskMapper).update(isNull(), any());
        verify(taskDispatchLimiter).release(50L);
    }

    @Test
    @DisplayName("AA-18 暂停：Python 失败不落 paused")
    void pause_pythonFailureKeepsExecuting() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));
        doThrow(new IllegalStateException("python down"))
                .when(pythonInternalClient).pauseTask(50L);

        assertThrows(BusinessException.class, () -> service.pause(1L, 50L));

        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("AA-18 恢复：paused → executing，Python 失败回滚 paused")
    void resume_pythonFailureRollsBackToPaused() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "paused"));
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        when(taskDispatchLimiter.tryAcquire(50L, 1L)).thenReturn(true);
        doThrow(new IllegalStateException("python down"))
                .when(pythonInternalClient).resumeTask(50L);

        assertThrows(BusinessException.class, () -> service.resume(1L, 50L));

        // CAS paused→executing 与失败回滚 executing→paused 各一次
        verify(taskMapper, times(2)).update(isNull(), any());
        verify(taskDispatchLimiter).release(50L);
    }

    @Test
    @DisplayName("AA-18 恢复：无并发槽 → 保持 paused，不调 Python")
    void resume_withoutSlotStaysPaused() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "paused"));
        when(taskDispatchLimiter.tryAcquire(50L, 1L)).thenReturn(false);

        assertThrows(BusinessException.class, () -> service.resume(1L, 50L));

        verify(pythonInternalClient, never()).resumeTask(anyLong());
        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("AA-18 恢复：已在执行 → 幂等返回，不重复调用 Python")
    void resume_alreadyExecutingIsIdempotent() {
        when(taskMapper.selectOne(any())).thenReturn(task(50L, 1L, 5L, "executing"));

        TaskActionData data = service.resume(1L, 50L);

        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient, never()).resumeTask(anyLong());
    }
}