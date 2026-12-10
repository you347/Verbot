package com.verbot.agent.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.request.AgentUpdateRequest;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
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
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.data.redis.core.RedisTemplate;

import tools.jackson.databind.ObjectMapper;

import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * Agent 与模型绑定（2026-12-10）单元测试。
 *
 * <p>覆盖：创建选模型同步 api_key_id/model_name、详情回填 model_id、
 * 只改 Key 时清空 model_id、停用/越权模型拒绝。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentModelBindingTest {

    private static final long USER_ID = 1L;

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

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
        TableInfoHelper.initTableInfo(assistant, Model.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    private AgentServiceImpl service() {
        return new AgentServiceImpl(agentMapper, agentSkillMapper, apiKeyMapper, modelMapper,
                taskMapper, pythonInternalClient, aesUtils, agentConfigAssembler,
                redisTemplate, objectMapper, workspaceService);
    }

    private ApiKey key(long id) {
        ApiKey key = new ApiKey();
        key.setId(id);
        key.setUserId(USER_ID);
        key.setProvider("bailian");
        key.setAlias("key-" + id);
        key.setIsActive(true);
        return key;
    }

    private Model model(long id, long apiKeyId, boolean active) {
        Model model = new Model();
        model.setId(id);
        model.setUserId(USER_ID);
        model.setApiKeyId(apiKeyId);
        model.setProvider("deepseek");
        model.setModelName("deepseek-chat");
        model.setDisplayName("DeepSeek Chat");
        model.setIsActive(active);
        return model;
    }

    @Test
    @DisplayName("create：选模型后同步 api_key_id/model_name，详情回填 model_id")
    void create_withModel_syncsKeyAndModelName() {
        when(apiKeyMapper.selectOne(any())).thenReturn(key(7L));
        when(modelMapper.selectOne(any())).thenReturn(model(3L, 9L, true));
        when(workspaceService.getOrCreateDefaultWorkspaceId(USER_ID)).thenReturn(10L);

        AtomicReference<Agent> saved = new AtomicReference<>();
        when(agentMapper.insert(any(Agent.class))).thenAnswer(inv -> {
            Agent agent = inv.getArgument(0);
            agent.setId(100L);
            saved.set(agent);
            return 1;
        });
        when(agentMapper.selectOne(any())).thenAnswer(inv -> saved.get());
        when(taskMapper.selectCount(any())).thenReturn(0L);

        AgentCreateRequest request = new AgentCreateRequest();
        request.setName("写作助手");
        request.setRoleDescription("负责写作");
        request.setSystemPrompt("你是写作助手");
        request.setApiKeyId(7L);
        request.setModelId(3L);

        var detail = service().create(USER_ID, request);

        assertEquals(3L, saved.get().getModelId());
        assertEquals(9L, saved.get().getApiKeyId(), "选模型后 api_key_id 以模型归属为准");
        assertEquals("deepseek-chat", saved.get().getModelName());
        assertEquals(3L, detail.getModelId());
    }

    @Test
    @DisplayName("create：停用模型 → 40001，不落库")
    void create_withInactiveModel_rejected() {
        when(apiKeyMapper.selectOne(any())).thenReturn(key(7L));
        when(modelMapper.selectOne(any())).thenReturn(model(3L, 9L, false));

        AgentCreateRequest request = new AgentCreateRequest();
        request.setName("写作助手");
        request.setRoleDescription("负责写作");
        request.setSystemPrompt("你是写作助手");
        request.setApiKeyId(7L);
        request.setModelId(3L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service().create(USER_ID, request));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(agentMapper, never()).insert(any(Agent.class));
    }

    @Test
    @DisplayName("update：只改 apiKeyId 时清空 model_id（避免模型与 Key 错配）")
    void update_keyOnly_clearsModelId() {
        Agent existing = new Agent();
        existing.setId(5L);
        existing.setUserId(USER_ID);
        existing.setApiKeyId(7L);
        existing.setIsDeleted(false);
        when(agentMapper.selectOne(any())).thenReturn(existing);
        when(apiKeyMapper.selectOne(any())).thenReturn(key(8L));
        when(agentMapper.update(isNull(), any())).thenReturn(1);
        when(taskMapper.selectCount(any())).thenReturn(0L);

        AgentUpdateRequest request = new AgentUpdateRequest();
        request.setApiKeyId(8L);

        service().update(USER_ID, 5L, request);

        ArgumentCaptor<Agent> captor = ArgumentCaptor.forClass(Agent.class);
        verify(agentMapper).updateById(captor.capture());
        assertEquals(8L, captor.getValue().getApiKeyId());
        assertNull(captor.getValue().getModelId());
        verify(agentMapper).update(isNull(), any());
    }

    @Test
    @DisplayName("update：选模型后同步 Key 与模型名")
    void update_withModel_syncsKeyAndModelName() {
        Agent existing = new Agent();
        existing.setId(5L);
        existing.setUserId(USER_ID);
        existing.setApiKeyId(7L);
        existing.setIsDeleted(false);
        when(agentMapper.selectOne(any())).thenReturn(existing);
        when(modelMapper.selectOne(any())).thenReturn(model(3L, 9L, true));
        when(apiKeyMapper.selectOne(any())).thenReturn(key(9L));
        when(taskMapper.selectCount(any())).thenReturn(0L);

        AgentUpdateRequest request = new AgentUpdateRequest();
        request.setModelId(3L);

        service().update(USER_ID, 5L, request);

        ArgumentCaptor<Agent> captor = ArgumentCaptor.forClass(Agent.class);
        verify(agentMapper).updateById(captor.capture());
        assertEquals(3L, captor.getValue().getModelId());
        assertEquals(9L, captor.getValue().getApiKeyId());
        assertEquals("deepseek-chat", captor.getValue().getModelName());
    }
}
