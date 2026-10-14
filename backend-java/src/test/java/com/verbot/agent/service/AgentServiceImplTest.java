package com.verbot.agent.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.AgentConfigPayload;
import com.verbot.agent.client.dto.AgentStartPayload;
import com.verbot.agent.dto.response.AgentActionData;
import com.verbot.agent.dto.response.AgentDeleteData;
import com.verbot.agent.dto.response.AgentListItem;
import com.verbot.agent.dto.response.AgentRealtimeStatus;
import com.verbot.agent.dto.response.AgentStatusData;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspaceService;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.redis.core.HashOperations;
import org.springframework.data.redis.core.RedisTemplate;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link AgentServiceImpl} 单元测试（纯 Mockito，不连 MySQL / Redis / Python）。
 *
 * <p>覆盖 T4 卡动作 16：CRUD、越权（404）、软删+回收站+恢复、Redis 状态直读、
 * 下发请求体（含 user_id 与解密 api_key）、api_key 不进响应。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentServiceImplTest {

    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentSkillMapper agentSkillMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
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

    private AgentServiceImpl service;

    /** 纯单测无 Spring 容器，需手工注册 MyBatis-Plus 的 TableInfo 以解析 lambda 列名。 */
    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        service = new AgentServiceImpl(agentMapper, agentSkillMapper, apiKeyMapper, taskMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, redisTemplate, objectMapper,
                workspaceService);
    }

    private Agent agent(long id, long userId) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(userId);
        agent.setName("demo-agent");
        agent.setStatus("idle");
        agent.setIsDeleted(false);
        agent.setMemoryEnabled(true);
        agent.setCreatedAt(LocalDateTime.now());
        return agent;
    }

    @Test
    @DisplayName("列表：返回分页记录（count + LIMIT/OFFSET 手工分页）")
    void list_returnsPagedRecords() {
        when(agentMapper.selectCount(any())).thenReturn(1L);
        when(agentMapper.selectList(any())).thenReturn(List.of(agent(10L, 1L)));

        PageResult<AgentListItem> result = service.list(1L, 1, 20, null, false);

        assertEquals(1L, result.getTotal());
        assertEquals(1, result.getRecords().size());
        assertEquals("demo-agent", result.getRecords().get(0).getName());
        verify(agentMapper).selectCount(any());
        verify(agentMapper).selectList(any());
    }

    @Test
    @DisplayName("详情：访问他人 Agent → 40402")
    void getDetail_notOwned_throwsAgentNotFound() {
        when(agentMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.getDetail(1L, 999L));

        assertEquals(ResultCode.AGENT_NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("启动：下发请求体含 user_id + 解密 api_key；响应不含明文")
    void start_dispatchesDecryptedKeyWithoutLeaking() {
        Agent agent = agent(5L, 1L);
        agent.setApiKeyId(7L);
        when(agentMapper.selectOne(any())).thenReturn(agent);

        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("qq-key");
        apiKey.setEncryptedKey("AES-CIPHERTEXT");
        when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        when(aesUtils.decrypt("AES-CIPHERTEXT")).thenReturn("sk-SECRET-ABCDEF123456");

        AgentConfigPayload config = new AgentConfigPayload();
        when(agentConfigAssembler.assemble(agent, "qq-key")).thenReturn(config);

        AgentActionData data = service.start(1L, 5L);

        ArgumentCaptor<AgentStartPayload> captor = ArgumentCaptor.forClass(AgentStartPayload.class);
        verify(pythonInternalClient).startAgent(eq(5L), captor.capture());
        assertEquals(1L, captor.getValue().getUserId());
        assertEquals("sk-SECRET-ABCDEF123456", captor.getValue().getApiKey());
        assertEquals("running", data.getStatus());
        assertFalse(data.getMessage().contains("sk-SECRET"), "响应不得回显 api_key 明文");
    }

    @Test
    @DisplayName("软删除：写入 is_deleted 且 expire_at=now+2 天")
    void delete_softDeletesWithGracePeriod() {
        when(agentMapper.selectOne(any())).thenReturn(agent(5L, 1L));

        AgentDeleteData data = service.delete(1L, 5L);

        assertNotNull(data.getExpireAt());
        verify(agentMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("恢复：不在回收站 → 40402")
    void restore_notInTrash_throwsAgentNotFound() {
        when(agentMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.restore(1L, 5L));

        assertEquals(ResultCode.AGENT_NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("实时状态：直连 Redis 读 agent:status:{uid}:{aid}，不调 Python")
    void status_readsRedisDirectly() {
        when(agentMapper.selectList(any())).thenReturn(List.of(agent(5L, 1L)));
        @SuppressWarnings("unchecked")
        HashOperations<String, String, String> hashOps = org.mockito.Mockito.mock(HashOperations.class);
        when(redisTemplate.<String, String>opsForHash()).thenReturn(hashOps);
        Map<String, String> hash = new HashMap<>();
        hash.put("status", "running");
        hash.put("task_id", "42");
        hash.put("agent_name", "demo-agent");
        hash.put("progress", "30");
        hash.put("message", "thinking");
        when(hashOps.entries("agent:status:1:5")).thenReturn(hash);

        AgentStatusData statusData = service.status(1L);

        assertEquals(1, statusData.getAgents().size());
        AgentRealtimeStatus realtime = statusData.getAgents().get(0);
        assertEquals("running", realtime.getStatus());
        assertEquals(42L, realtime.getTaskId());
        assertEquals(30, realtime.getProgress());
        verify(hashOps).entries("agent:status:1:5");
        verifyNoInteractions(pythonInternalClient);
        verify(agentMapper, never()).selectCount(any());
    }
}