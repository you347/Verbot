package com.verbot.agent.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.dto.request.AgentCreateRequest;
import com.verbot.agent.dto.response.AgentCandidate;
import com.verbot.agent.dto.response.AgentDetail;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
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
import org.springframework.data.redis.core.RedisTemplate;

import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * M1-A · Agent 注册表 + 能力契约单元测试（纯 Mockito，不连 MySQL / Redis / Python）。
 *
 * <p>覆盖：① 创建 Agent 可带能力契约（capability_contract/tags/info_types/comm_permissions）
 * 并落库、详情可见；② 按「信息类型 / 能力标签」筛选候选 Agent（简单内存过滤）。
 * 能力相关的 JSON 在实体中以 {@code String} 列存储，在 DTO 层按契约类型
 * （object / array&lt;string&gt;）反序列化，不做过度强类型化（任务书 M1-A 陷阱①）。</p>
 */
@ExtendWith(MockitoExtension.class)
class AgentRegistryCapabilityTest {

    private static final long USER_ID = 1L;

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentSkillMapper agentSkillMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private com.verbot.model.mapper.ModelMapper modelMapper;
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
        service = new AgentServiceImpl(agentMapper, agentSkillMapper, apiKeyMapper, modelMapper, taskMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, redisTemplate, objectMapper,
                workspaceService);
    }

    private Agent agent(long id, String name, String infoTypes, String capabilityTags) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(USER_ID);
        agent.setName(name);
        agent.setStatus("idle");
        agent.setIsDeleted(false);
        agent.setInfoTypes(infoTypes);
        agent.setCapabilityTags(capabilityTags);
        return agent;
    }

    @Test
    @DisplayName("创建：可带能力契约等新字段并落库，详情回读一致")
    void create_persistsCapabilityContract() {
        ApiKey key = new ApiKey();
        key.setId(7L);
        key.setUserId(USER_ID);
        key.setAlias("k");

        when(agentMapper.selectCount(any())).thenReturn(0L);
        when(apiKeyMapper.selectOne(any())).thenReturn(key);
        // 模拟自增主键回填，避免 buildDetail 以 null id 解箱
        doAnswer(invocation -> {
            Agent inserted = invocation.getArgument(0);
            inserted.setId(100L);
            return 1;
        }).when(agentMapper).insert(any(Agent.class));
        when(agentMapper.selectOne(any())).thenReturn(
                agent(100L, "分析员", "[\"market_data\"]", "[\"analysis\"]"));
        when(taskMapper.selectCount(any())).thenReturn(0L);
        when(agentConfigAssembler.loadSkillRefs(anyLong())).thenReturn(List.of());

        AgentCreateRequest request = new AgentCreateRequest();
        request.setName("分析员");
        request.setRoleDescription("负责数据分析");
        request.setSystemPrompt("你是分析员");
        request.setApiKeyId(7L);
        request.setCapabilityContract(Map.of("input", Map.of("type", "object")));
        request.setCapabilityTags(List.of("analysis"));
        request.setInfoTypes(List.of("market_data"));
        request.setCommPermissions(Map.of("can_request", List.of("*")));

        AgentDetail detail = service.create(USER_ID, request);

        ArgumentCaptor<Agent> captor = ArgumentCaptor.forClass(Agent.class);
        verify(agentMapper).insert(captor.capture());
        Agent saved = captor.getValue();
        assertEquals("{\"input\":{\"type\":\"object\"}}", saved.getCapabilityContract());
        assertEquals("[\"analysis\"]", saved.getCapabilityTags());
        assertEquals("[\"market_data\"]", saved.getInfoTypes());
        assertEquals("{\"can_request\":[\"*\"]}", saved.getCommPermissions());

        assertEquals(List.of("analysis"), detail.getCapabilityTags());
        assertEquals(List.of("market_data"), detail.getInfoTypes());
    }

    @Test
    @DisplayName("候选筛选：按信息类型精确整词匹配，不误伤子串")
    void findCandidates_filtersByInfoType() {
        when(agentMapper.selectList(any())).thenReturn(List.of(
                agent(1L, "研究员", "[\"market_data\",\"news\"]", "[\"analysis\"]"),
                agent(2L, "写作", "[\"copywriting\"]", "[\"writing\"]")));

        List<AgentCandidate> byInfo = service.findCandidates(USER_ID, "market_data", null);
        assertEquals(1, byInfo.size());
        assertEquals(1L, byInfo.get(0).getId());
        assertEquals(List.of("market_data", "news"), byInfo.get(0).getInfoTypes());

        // 子串（market）不得命中 market_data
        List<AgentCandidate> bySubstring = service.findCandidates(USER_ID, "market", null);
        assertEquals(0, bySubstring.size());
    }

    @Test
    @DisplayName("候选筛选：按能力标签匹配；双维度皆空则不过滤")
    void findCandidates_filtersByCapabilityTagAndNoFilter() {
        when(agentMapper.selectList(any())).thenReturn(List.of(
                agent(1L, "研究员", "[\"market_data\"]", "[\"analysis\"]"),
                agent(2L, "写作", "[\"copywriting\"]", "[\"writing\"]")));

        List<AgentCandidate> byTag = service.findCandidates(USER_ID, null, "writing");
        assertEquals(1, byTag.size());
        assertEquals(2L, byTag.get(0).getId());

        List<AgentCandidate> all = service.findCandidates(USER_ID, null, null);
        assertEquals(2, all.size());
    }
}