package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.MemorySearchData;
import com.verbot.agent.client.dto.MemorySearchPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.response.MemorySemanticSearchData;
import com.verbot.memory.entity.AgentMemory;
import com.verbot.memory.mapper.AgentMemoryMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link MemoryServiceImpl#semanticSearch} 单元测试（P3 / T38，纯 Mockito）。
 *
 * <p>覆盖：scope=global 委托与回查、scope=agent 委托与归属、悬空索引（DB 已删）跳过、
 * 空查询 / 非法 scope / 越界 top_k / 缺 agent_id 的 40001、Python 失败原样上抛。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryServiceImplSemanticSearchTest {

    private static final long USER_ID = 1L;

    private static final long AGENT_ID = 5L;

    @Mock
    private GlobalMemoryMapper globalMemoryMapper;

    @Mock
    private AgentMemoryMapper agentMemoryMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private PythonInternalClient pythonInternalClient;

    @Mock
    private MemoryVectorSyncOutbox vectorSyncOutbox;

    @Mock
    private com.verbot.memory.repository.GlobalMemoryAuthorityRepository authorityRepository;

    private MemoryServiceImpl service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, GlobalMemory.class);
        TableInfoHelper.initTableInfo(assistant, AgentMemory.class);
    }

    @BeforeEach
    void setUp() {
        service = new MemoryServiceImpl(globalMemoryMapper, agentMemoryMapper, agentMapper,
                pythonInternalClient, vectorSyncOutbox, authorityRepository);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static MemorySearchData rawHits(long memoryId, Long agentId, double distance) {
        MemorySearchData.Item item = new MemorySearchData.Item();
        item.setMemoryId(memoryId);
        item.setAgentId(agentId);
        item.setMemoryType(agentId == null ? "global_memory" : "agent_memory");
        item.setContent("chroma document");
        item.setDistance(distance);
        MemorySearchData data = new MemorySearchData();
        data.setItems(List.of(item));
        return data;
    }

    private static GlobalMemory globalMemory(long id) {
        GlobalMemory memory = new GlobalMemory();
        memory.setId(id);
        memory.setCategory("preference");
        memory.setContent("用户偏好先给结论");
        memory.setSource("manual");
        memory.setCreatedAt(LocalDateTime.of(2026, 10, 30, 9, 0));
        return memory;
    }

    private static AgentMemory agentMemory(long id, long agentId) {
        AgentMemory memory = new AgentMemory();
        memory.setId(id);
        memory.setAgentId(agentId);
        memory.setCategory("task_preference");
        memory.setContent("整理文件先按扩展名分组");
        memory.setSource("ai_auto");
        memory.setExpiryType("permanent");
        memory.setCreatedAt(LocalDateTime.of(2026, 10, 30, 9, 30));
        return memory;
    }

    // ---------------------------------------------------------------------
    // global
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("global：转发 Python 后按 memory_id 回查本库，内容以 DB 为准")
    void semanticSearch_global_usesDbContent() {
        when(pythonInternalClient.searchMemories(any())).thenReturn(rawHits(7L, null, 0.12));
        when(globalMemoryMapper.selectOne(any())).thenReturn(globalMemory(7L));

        MemorySemanticSearchData data = service.semanticSearch("我喜欢什么风格", "global", null, 5);

        assertEquals("我喜欢什么风格", data.query());
        assertEquals("global", data.scope());
        assertEquals(1, data.items().size());
        assertEquals(7L, data.items().get(0).getId());
        assertEquals("用户偏好先给结论", data.items().get(0).getContent(), "不得回传 Chroma 原始文档");
        assertEquals(0.12, data.items().get(0).getDistance());

        ArgumentCaptor<MemorySearchPayload> captor = ArgumentCaptor.forClass(MemorySearchPayload.class);
        verify(pythonInternalClient).searchMemories(captor.capture());
        assertEquals(USER_ID, captor.getValue().getUserId());
        assertEquals("global", captor.getValue().getScope());
        assertEquals(5, captor.getValue().getTopK());
    }

    @Test
    @DisplayName("global：悬空索引（DB 已删/越权）不进结果")
    void semanticSearch_global_skipsDanglingHit() {
        when(pythonInternalClient.searchMemories(any())).thenReturn(rawHits(7L, null, 0.1));
        when(globalMemoryMapper.selectOne(any())).thenReturn(null);

        MemorySemanticSearchData data = service.semanticSearch("x", "global", null, 5);

        assertTrue(data.items().isEmpty());
    }

    // ---------------------------------------------------------------------
    // agent
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("agent：先校验归属，再转发 Python，并按 agent_id 回查私有表")
    void semanticSearch_agent_checksOwnershipAndMapsItem() {
        when(agentMapper.selectCount(any())).thenReturn(1L);
        when(pythonInternalClient.searchMemories(any())).thenReturn(rawHits(9L, AGENT_ID, 0.2));
        when(agentMemoryMapper.selectOne(any())).thenReturn(agentMemory(9L, AGENT_ID));

        MemorySemanticSearchData data = service.semanticSearch("文件怎么整理", "agent", AGENT_ID, 3);

        assertEquals("agent", data.scope());
        assertEquals(1, data.items().size());
        assertEquals(AGENT_ID, data.items().get(0).getAgentId());
        assertEquals("整理文件先按扩展名分组", data.items().get(0).getContent());
        verify(agentMapper).selectCount(any());

        ArgumentCaptor<MemorySearchPayload> captor = ArgumentCaptor.forClass(MemorySearchPayload.class);
        verify(pythonInternalClient).searchMemories(captor.capture());
        assertEquals(AGENT_ID, captor.getValue().getAgentId());
        assertEquals(3, captor.getValue().getTopK());
    }

    @Test
    @DisplayName("agent：Agent 不属于当前用户 → 40402，且不调用 Python")
    void semanticSearch_agentNotOwned_throwsAgentNotFound() {
        when(agentMapper.selectCount(any())).thenReturn(0L);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.semanticSearch("x", "agent", AGENT_ID, 5));

        assertEquals(ResultCode.AGENT_NOT_FOUND.getCode(), ex.getCode());
        Mockito.verifyNoInteractions(pythonInternalClient);
    }

    // ---------------------------------------------------------------------
    // 参数校验
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("空查询 / 非法 scope / top_k 越界 / agent 缺 id 均 40001")
    void semanticSearch_validation() {
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> service.semanticSearch("   ", "global", null, 5)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> service.semanticSearch("x", "all", null, 5)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> service.semanticSearch("x", "global", null, 21)).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> service.semanticSearch("x", "agent", null, 5)).getCode());
        Mockito.verifyNoInteractions(pythonInternalClient);
    }

    // ---------------------------------------------------------------------
    // 上游失败：原样上报，不降级
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("Python 不可用 → 业务错误上抛，不回退关键词查询")
    void semanticSearch_pythonFailurePropagates() {
        when(pythonInternalClient.searchMemories(any()))
                .thenThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "无法连接 Python 内部服务"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.semanticSearch("x", "global", null, 5));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        Mockito.verifyNoInteractions(globalMemoryMapper);
    }
}
