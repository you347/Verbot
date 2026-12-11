package com.verbot.agent.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.util.AesUtils;
import com.verbot.mcp.service.McpServerService;
import com.verbot.model.entity.Model;
import com.verbot.model.mapper.ModelMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspaceService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * Agent ↔ MCP 服务器绑定（2026-12-11）单元测试。
 *
 * <p>覆盖：更新请求携带 {@code mcpServerIds} 时替换绑定；详情回填绑定 ID。
 * MCP 服务以 Mock 注入（字段注入），不依赖真实数据库/登录态。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentMcpBindingTest {

    private static final long USER_ID = 1L;

    private static final long AGENT_ID = 10L;

    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentSkillMapper agentSkillMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private ModelMapper modelMapper;
    @Mock
    private TaskMapper taskMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private RedisTemplate<String, String> redisTemplate;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private WorkspaceService workspaceService;
    @Mock
    private McpServerService mcpServerService;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, Model.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);
    }

    private AgentServiceImpl service() {
        AgentServiceImpl service = new AgentServiceImpl(agentMapper, agentSkillMapper, apiKeyMapper,
                modelMapper, taskMapper, pythonInternalClient, aesUtils, agentConfigAssembler,
                redisTemplate, objectMapper, workspaceService);
        ReflectionTestUtils.setField(service, "mcpServerService", mcpServerService);
        return service;
    }

    private Agent agent() {
        Agent agent = new Agent();
        agent.setId(AGENT_ID);
        agent.setUserId(USER_ID);
        agent.setName("测试Agent");
        agent.setIsDeleted(false);
        agent.setStatus("idle");
        return agent;
    }

    @Test
    @DisplayName("更新 Agent 携带 MCP 绑定 → 委托 MCP 服务替换绑定")
    void updateReplacesMcpBindings() {
        AgentServiceImpl service = service();
        when(agentMapper.selectOne(any())).thenReturn(agent());
        when(taskMapper.selectCount(any())).thenReturn(0L);
        when(agentConfigAssembler.loadToolRefs(AGENT_ID)).thenReturn(List.of());
        when(agentConfigAssembler.loadSkillRefs(AGENT_ID)).thenReturn(List.of());
        when(mcpServerService.listBoundServerIds(AGENT_ID)).thenReturn(List.of(5L, 6L));

        AgentUpdateRequest request = new AgentUpdateRequest();
        request.setMcpServerIds(List.of(5L, 6L));

        AgentDetail detail = service.update(USER_ID, AGENT_ID, request);

        verify(mcpServerService).replaceBindings(USER_ID, AGENT_ID, List.of(5L, 6L));
        assertEquals(List.of(5L, 6L), detail.getMcpServerIds());
    }

    @Test
    @DisplayName("更新 Agent 不携带 MCP 字段 → 不触碰绑定")
    void updateWithoutMcpFieldKeepsBindings() {
        AgentServiceImpl service = service();
        when(agentMapper.selectOne(any())).thenReturn(agent());
        when(agentMapper.updateById(any(Agent.class))).thenReturn(1);
        when(taskMapper.selectCount(any())).thenReturn(0L);
        when(agentConfigAssembler.loadToolRefs(AGENT_ID)).thenReturn(List.of());
        when(agentConfigAssembler.loadSkillRefs(AGENT_ID)).thenReturn(List.of());
        when(mcpServerService.listBoundServerIds(AGENT_ID)).thenReturn(List.of(5L));

        AgentUpdateRequest request = new AgentUpdateRequest();
        request.setName("改名");

        service.update(USER_ID, AGENT_ID, request);

        verify(mcpServerService, org.mockito.Mockito.never())
                .replaceBindings(org.mockito.ArgumentMatchers.anyLong(), eq(AGENT_ID), any());
    }
}
