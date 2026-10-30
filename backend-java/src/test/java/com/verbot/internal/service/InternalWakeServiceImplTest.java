package com.verbot.internal.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.auth.entity.User;
import com.verbot.auth.mapper.UserMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.internal.dto.WakeExecuteData;
import com.verbot.internal.dto.WakeExecuteRequest;
import com.verbot.task.dto.request.TaskCreateRequest;
import com.verbot.task.service.TaskService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link InternalWakeServiceImpl} 单元测试（纯 Mockito，不连 MySQL / Python）。
 */
@ExtendWith(MockitoExtension.class)
class InternalWakeServiceImplTest {

    @Mock
    private UserMapper userMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private TaskService taskService;

    private InternalWakeServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
    }

    @BeforeEach
    void setUp() {
        service = new InternalWakeServiceImpl(userMapper, agentMapper, taskService);
    }

    private WakeExecuteRequest request(Long userId, Long agentId, String inputText) {
        WakeExecuteRequest request = new WakeExecuteRequest();
        request.setUserId(userId);
        request.setAgentId(agentId);
        request.setInputText(inputText);
        return request;
    }

    private User user(long id) {
        User user = new User();
        user.setId(id);
        user.setIsDeleted(false);
        return user;
    }

    private Agent agent(long id, long userId, String workspacePath) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(userId);
        agent.setWorkspacePath(workspacePath);
        agent.setIsDeleted(false);
        return agent;
    }

    @Test
    @DisplayName("成功：指定工作区与会话，复用 createAndDispatch 建任务并派发")
    void execute_success_passesThroughWorkspaceAndSession() {
        when(userMapper.selectById(1L)).thenReturn(user(1L));
        when(agentMapper.selectOne(any())).thenReturn(agent(3L, 1L, "C:/agent-workspace"));
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(123L);

        WakeExecuteRequest request = request(1L, 3L, "列出任务列表");
        request.setWorkspacePath("C:/wake-workspace");
        request.setSessionId("sess-wake-1");

        WakeExecuteData data = service.execute(request);

        assertEquals(123L, data.getTaskId());
        assertEquals("executing", data.getStatus());

        ArgumentCaptor<TaskCreateRequest> captor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).createAndDispatch(org.mockito.ArgumentMatchers.eq(1L), captor.capture());
        TaskCreateRequest dispatched = captor.getValue();
        assertEquals(3L, dispatched.getAgentId());
        assertEquals("列出任务列表", dispatched.getInputText());
        assertEquals("text", dispatched.getInputType());
        assertEquals("goal", dispatched.getCommandMode());
        assertEquals("C:/wake-workspace", dispatched.getWorkspacePath());
        assertEquals("sess-wake-1", dispatched.getSessionId());
        assertNull(dispatched.getTokenBudget());
    }

    @Test
    @DisplayName("成功：未带工作区时回落到 Agent 配置的工作区；未带会话时交给服务端生成")
    void execute_success_fallsBackToAgentWorkspace() {
        when(userMapper.selectById(1L)).thenReturn(user(1L));
        when(agentMapper.selectOne(any())).thenReturn(agent(3L, 1L, "C:/agent-workspace"));
        when(taskService.createAndDispatch(anyLong(), any(TaskCreateRequest.class))).thenReturn(456L);

        WakeExecuteData data = service.execute(request(1L, 3L, "列出任务列表"));

        assertEquals(456L, data.getTaskId());
        ArgumentCaptor<TaskCreateRequest> captor = ArgumentCaptor.forClass(TaskCreateRequest.class);
        verify(taskService).createAndDispatch(org.mockito.ArgumentMatchers.eq(1L), captor.capture());
        assertEquals("C:/agent-workspace", captor.getValue().getWorkspacePath());
        assertNull(captor.getValue().getSessionId());
    }

    @Test
    @DisplayName("agent 不存在或不属于该 user → 40001，且不建任务")
    void execute_agentNotOwned_returns40001() {
        when(userMapper.selectById(1L)).thenReturn(user(1L));
        when(agentMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.execute(request(1L, 3L, "列出任务列表")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertEquals("agent_id 不存在或不属于该 user_id", ex.getMessage());
        verify(taskService, never()).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }

    @Test
    @DisplayName("user_id 不存在 → 40001，且不建任务")
    void execute_userNotExist_returns40001() {
        when(userMapper.selectById(9L)).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.execute(request(9L, 3L, "列出任务列表")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertEquals("user_id 不存在", ex.getMessage());
        verify(taskService, never()).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }

    @Test
    @DisplayName("user 已软删 → 40001，且不建任务")
    void execute_userDeleted_returns40001() {
        User deleted = user(1L);
        deleted.setIsDeleted(true);
        when(userMapper.selectById(1L)).thenReturn(deleted);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.execute(request(1L, 3L, "列出任务列表")));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(agentMapper, never()).selectOne(any());
        verify(taskService, never()).createAndDispatch(anyLong(), any(TaskCreateRequest.class));
    }
}