package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.MemoryReindexPayload;
import com.verbot.agent.client.dto.MemoryReindexResult;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.response.MemoryReindexData;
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
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link MemoryServiceImpl#reindexGlobal} 单元测试（W3-A，纯 Mockito）。
 *
 * <p>覆盖 250 条 → 3 批、0 条不调 Python、Python 失败上抛、批次 payload 结构。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryServiceImplReindexTest {

    private static final long USER_ID = 1L;

    @Mock
    private GlobalMemoryMapper globalMemoryMapper;

    @Mock
    private AgentMemoryMapper agentMemoryMapper;

    @Mock
    private AgentMapper agentMapper;

    @Mock
    private PythonInternalClient pythonInternalClient;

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
        service = new MemoryServiceImpl(globalMemoryMapper, agentMemoryMapper, agentMapper, pythonInternalClient);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static List<GlobalMemory> memories(long startId, int count) {
        List<GlobalMemory> rows = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            GlobalMemory memory = new GlobalMemory();
            memory.setId(startId + i);
            memory.setUserId(USER_ID);
            memory.setCategory("preference");
            memory.setContent("记忆内容-" + (startId + i));
            memory.setIsDeleted(false);
            memory.setCreatedAt(LocalDateTime.of(2026, 10, 30, 9, 0));
            rows.add(memory);
        }
        return rows;
    }

    private static MemoryReindexResult result(long indexed, long skipped) {
        MemoryReindexResult result = new MemoryReindexResult();
        result.setIndexed(indexed);
        result.setSkipped(skipped);
        result.setCollectionName("user_" + USER_ID + "_global");
        result.setDegraded(false);
        return result;
    }

    @Test
    @DisplayName("250 条 → 3 批调用，计数汇总；批次大小 100/100/50")
    void reindexGlobal_batchesAndAggregates() {
        when(globalMemoryMapper.selectCount(any())).thenReturn(250L);
        when(globalMemoryMapper.selectList(any()))
                .thenReturn(memories(1, 100))
                .thenReturn(memories(101, 100))
                .thenReturn(memories(201, 50));
        when(pythonInternalClient.reindexMemories(any()))
                .thenReturn(result(80, 20))
                .thenReturn(result(60, 40))
                .thenReturn(result(10, 40));

        MemoryReindexData data = service.reindexGlobal();

        assertEquals(250, data.total());
        assertEquals(150, data.indexed());
        assertEquals(100, data.skipped());

        ArgumentCaptor<MemoryReindexPayload> captor = ArgumentCaptor.forClass(MemoryReindexPayload.class);
        verify(pythonInternalClient, Mockito.times(3)).reindexMemories(captor.capture());
        List<MemoryReindexPayload> payloads = captor.getAllValues();
        assertEquals(100, payloads.get(0).getItems().size());
        assertEquals(100, payloads.get(1).getItems().size());
        assertEquals(50, payloads.get(2).getItems().size());
        assertEquals(USER_ID, payloads.get(0).getUserId());
        assertEquals(101, payloads.get(1).getItems().get(0).getMemoryId());
    }

    @Test
    @DisplayName("0 条 → 直接返回 0/0/0，不调用 Python")
    void reindexGlobal_noRows() {
        when(globalMemoryMapper.selectCount(any())).thenReturn(0L);

        MemoryReindexData data = service.reindexGlobal();

        assertEquals(0, data.total());
        assertEquals(0, data.indexed());
        assertEquals(0, data.skipped());
        verifyNoInteractions(pythonInternalClient);
        verify(globalMemoryMapper, Mockito.never()).selectList(any());
    }

    @Test
    @DisplayName("Python 失败 → 50001 上抛，不伪造成功")
    void reindexGlobal_pythonFailurePropagates() {
        when(globalMemoryMapper.selectCount(any())).thenReturn(100L);
        when(globalMemoryMapper.selectList(any())).thenReturn(memories(1, 100));
        when(pythonInternalClient.reindexMemories(any()))
                .thenThrow(new BusinessException(ResultCode.INTERNAL_ERROR, "Python 索引重建失败"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.reindexGlobal());
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }
}
