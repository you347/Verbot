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
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.dto.request.TaskInputRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.dto.response.TaskCreateData;
import com.verbot.task.dto.response.TaskRetryData;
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
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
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
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper);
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
}