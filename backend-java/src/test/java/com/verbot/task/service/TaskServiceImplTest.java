package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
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
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.request.TaskUpdateRequest;
import com.verbot.task.dto.request.SessionMessageRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskDetail;
import com.verbot.task.dto.response.TaskListItem;
import com.verbot.task.dto.response.TaskPlanStepsData;
import com.verbot.task.dto.response.TaskRetryData;
import com.verbot.task.dto.response.SessionMessageData;
import com.verbot.task.dto.response.TaskStepData;
import com.verbot.task.entity.Task;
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

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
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

    private TaskServiceImpl service;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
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
        service = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper,
                userSettingMapper, jdbcTemplate);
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
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private TaskCreateRequest createRequest(long agentId) {
        TaskCreateRequest request = new TaskCreateRequest();
        request.setAgentId(agentId);
        request.setInputText("帮我做一个演示");
        request.setInputType("text");
        request.setCommandMode("goal");
        request.setWorkspacePath("/tmp/ws");
        return request;
    }

    /** 会话消息请求：默认带上「新开任务」所需的全部字段，个别用例可再改。 */
    private SessionMessageRequest message(String content) {
        SessionMessageRequest request = new SessionMessageRequest();
        request.setContent(content);
        request.setInputType("text");
        request.setAgentId(5L);
        request.setCommandMode("goal");
        request.setWorkspacePath("/tmp/ws");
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
        // 第一次是配额校验，第二次是 session 归属校验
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
    @DisplayName("新建：session_id 属于别的用户 → 40001，且不落库")
    void create_rejectsForeignSessionId() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        // 配额 0 通过；归属校验查到 1 条属于别人
        when(taskMapper.selectCount(any())).thenReturn(0L, 1L);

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
    @DisplayName("会话消息：最新一条 waiting_input → 续写它，不新建、不另派发")
    void sendMessage_waitingInput_repliesToExistingTask() {
        Task waiting = task(70L, 1L, 5L, "waiting_input");
        when(taskMapper.selectOne(any())).thenReturn(waiting);

        SessionMessageData data = service.sendMessage(1L, "chat-a", message("继续，把结果写进 SUMMARY.md"));

        assertEquals("input", data.getAction());
        assertEquals(70L, data.getTaskId());
        assertEquals("executing", data.getStatus());
        assertEquals("chat-a", data.getSessionId());
        verify(taskMapper, org.mockito.Mockito.never()).insert(any(Task.class));
        verify(pythonInternalClient).submitTaskInput(org.mockito.ArgumentMatchers.eq(70L), any());
    }

    @Test
    @DisplayName("会话消息：最新一条仍在执行 → 40001（不并行、不落库）")
    void sendMessage_runningTask_rejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(71L, 1L, 5L, "executing"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.sendMessage(1L, "chat-a", message("再来一条")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, org.mockito.Mockito.never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("会话消息：Python 已无挂起运行时（404）→ 降级为同会话新开，不报 500")
    void sendMessage_staleWaitingInput_fallsBackToNewTask() {
        Task waiting = task(72L, 1L, 5L, "waiting_input");
        waiting.setSessionId("chat-d");
        Task created = task(201L, 1L, 5L, "created");
        created.setSessionId("chat-d");
        // 1) 找会话最新一条  2) replyInput 里的归属校验  3) execute 里的归属校验
        when(taskMapper.selectOne(any())).thenReturn(waiting, waiting, created);
        doThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "调用 Python 内部接口失败（HTTP 404）"))
                .when(pythonInternalClient).submitTaskInput(org.mockito.ArgumentMatchers.anyLong(), any());

        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L, 7L));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId(201L);
            return 1;
        }).when(taskMapper).insert(any(Task.class));
        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-XYZ");
        when(agentConfigAssembler.assemble(any(Agent.class), org.mockito.ArgumentMatchers.eq("qq-key")))
                .thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);

        SessionMessageData data = service.sendMessage(1L, "chat-d", message("再来一句"));

        assertEquals("created", data.getAction());
        assertEquals(201L, data.getTaskId());
        verify(pythonInternalClient).executeTask(any(TaskExecutePayload.class));
    }

    @Test
    @DisplayName("会话消息：Python 连不上（非 404）→ 原样报错，不偷偷新开一条")
    void sendMessage_pythonDown_propagates() {
        when(taskMapper.selectOne(any())).thenReturn(task(73L, 1L, 5L, "waiting_input"));
        doThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "无法连接 Python 内部服务"))
                .when(pythonInternalClient).submitTaskInput(org.mockito.ArgumentMatchers.anyLong(), any());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.sendMessage(1L, "chat-e", message("再来一句")));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(taskMapper, org.mockito.Mockito.never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("会话消息：会话为空 → 用同一 session_id 新开并立即下发")
    void sendMessage_emptySession_createsAndDispatches() {
        Task created = task(200L, 1L, 5L, "created");
        created.setSessionId("chat-b");
        // 第一次 selectOne 是「找会话里最新一条」（空会话 → null），第二次是 execute 里的归属校验
        when(taskMapper.selectOne(any())).thenReturn(null, created);
        Agent agent = agent(5L, 1L, 7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);
        when(taskMapper.selectCount(any())).thenReturn(0L);
        doAnswer(inv -> {
            ((Task) inv.getArgument(0)).setId(200L);
            return 1;
        }).when(taskMapper).insert(any(Task.class));

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-XYZ");
        when(agentConfigAssembler.assemble(any(Agent.class), org.mockito.ArgumentMatchers.eq("qq-key")))
                .thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);

        SessionMessageData data = service.sendMessage(1L, "chat-b", message("第一句"));

        assertEquals("created", data.getAction());
        assertEquals(200L, data.getTaskId());
        assertEquals("executing", data.getStatus());

        ArgumentCaptor<Task> inserted = ArgumentCaptor.forClass(Task.class);
        verify(taskMapper).insert(inserted.capture());
        assertEquals("chat-b", inserted.getValue().getSessionId());

        ArgumentCaptor<TaskExecutePayload> dispatched = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(dispatched.capture());
        assertEquals(200L, dispatched.getValue().getTaskId());
    }

    @Test
    @DisplayName("会话消息：要新开却不给 agent_id → 40001")
    void sendMessage_newTaskRequiresAgent() {
        when(taskMapper.selectOne(any())).thenReturn(null);
        SessionMessageRequest request = message("没有 agent");
        request.setAgentId(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.sendMessage(1L, "chat-c", request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, org.mockito.Mockito.never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("会话消息：session_id 为空 → 40001")
    void sendMessage_blankSessionId_rejected() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.sendMessage(1L, "   ", message("无所谓")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("改预算：已停下（error）的允许改 —— 值本身由 e2e 校验，这里只挡回归")
    void update_budgetAllowedWhenStopped() {
        Task stopped = task(80L, 1L, 5L, "error");
        stopped.setTokenBudget(100);
        when(taskMapper.selectOne(any())).thenReturn(stopped);
        when(taskStepMapper.selectList(any())).thenReturn(List.of());

        TaskUpdateRequest request = new TaskUpdateRequest();
        request.setTokenBudget(5000);

        service.updateTask(1L, 80L, request);

        verify(taskMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("改预算：执行中的任务拒绝（预算已进图状态，改库不会影响本轮）")
    void update_budgetRejectedWhileExecuting() {
        when(taskMapper.selectOne(any())).thenReturn(task(81L, 1L, 5L, "executing"));

        TaskUpdateRequest request = new TaskUpdateRequest();
        request.setTokenBudget(5000);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.updateTask(1L, 81L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, org.mockito.Mockito.never()).update(any(), any());
    }

    @Test
    @DisplayName("改预算：非正整数 → 40001，不落库")
    void update_budgetRejectedWhenNonPositive() {
        when(taskMapper.selectOne(any())).thenReturn(task(82L, 1L, 5L, "error"));

        TaskUpdateRequest request = new TaskUpdateRequest();
        request.setTokenBudget(0);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.updateTask(1L, 82L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(taskMapper, org.mockito.Mockito.never()).update(any(), any());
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
        when(agentConfigAssembler.assemble(agent, "qq-key")).thenReturn(config);
        when(taskStepMapper.selectCount(any())).thenReturn(0L);

        TaskActionData data = service.execute(1L, 50L);

        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        TaskExecutePayload payload = captor.getValue();
        assertEquals(50L, payload.getTaskId());
        assertEquals(5L, payload.getAgentId());
        assertEquals(1L, payload.getUserId());
        assertSame(config, payload.getAgentConfig());
        assertEquals("executing", data.getStatus());
        verify(taskMapper).update(isNull(), any());
        verify(taskStepMapper).insert(any(TaskStep.class));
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
                userSettingMapper, jdbcTemplate);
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
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(false);

        TaskActionData data = service.confirm(1L, 50L, request);

        assertEquals("cancelled", data.getStatus());
        verify(taskMapper).update(isNull(), any());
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
        when(agentConfigAssembler.assemble(agent, "qq-key")).thenReturn(new AgentConfigPayload());
        when(taskStepMapper.selectCount(any())).thenReturn(0L);

        TaskRetryData data = service.retry(1L, 50L);

        assertEquals(1, data.getRetryCount());
        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).executeTask(any());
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
        TaskInputRequest request = new TaskInputRequest();
        request.setContent("继续");
        request.setInputType("text");

        TaskActionData data = service.replyInput(1L, 50L, request);

        assertEquals("executing", data.getStatus());
        verify(pythonInternalClient).submitTaskInput(eq(50L), any());
    }

    // ------------------------------------------------------------------
    // T32：计划步骤可编辑（PUT plan-steps / confirm.modified_steps）
    // ------------------------------------------------------------------

    @Test
    @DisplayName("修改计划：order 重排 1..N、工具缺省 none、整体落库")
    void updatePlanSteps_renumbersAndPersists() {
        when(taskMapper.selectOne(any())).thenReturn(task(60L, 1L, 5L, "planning"));
        when(objectMapper.writeValueAsString(any())).thenReturn("[{\"order\":1}]");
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
}