package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.memory.dto.request.GlobalMemoryCreateRequest;
import com.verbot.memory.dto.request.GlobalMemoryUpdateRequest;
import com.verbot.memory.entity.AgentMemory;
import com.verbot.memory.mapper.AgentMemoryMapper;
import com.verbot.memory.repository.GlobalMemoryAuthorityRepository;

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
import org.springframework.test.util.ReflectionTestUtils;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * 全局记忆生命周期 → 同步箱（CLC-R1 / R1-A）。
 *
 * <p>断言：create/approve/reject/update/delete 在**同一事务**内调用入箱，且 UPDATE 递增
 * {@code version}；幂等审核（已是目标态）不再入箱。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryServiceImplLifecycleSyncTest {

    private static final long USER_ID = 1L;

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
    private GlobalMemoryAuthorityRepository authorityRepository;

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

    private static GlobalMemory memory(long id, String status) {
        GlobalMemory memory = new GlobalMemory();
        memory.setId(id);
        memory.setUserId(USER_ID);
        memory.setCategory("preference");
        memory.setContent("内容-" + id);
        memory.setSource("ai_extracted");
        memory.setReviewStatus(status);
        memory.setIsDeleted(false);
        memory.setCreatedAt(LocalDateTime.of(2026, 12, 2, 9, 0));
        return memory;
    }

    @SuppressWarnings("unchecked")
    private static LambdaUpdateWrapper<GlobalMemory> captureUpdate(GlobalMemoryMapper mapper) {
        ArgumentCaptor<Wrapper<GlobalMemory>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(mapper).update(isNull(), captor.capture());
        return (LambdaUpdateWrapper<GlobalMemory>) captor.getValue();
    }

    @Test
    @DisplayName("approve：version+1 且入箱一次")
    void approve_enqueues() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(10L, "pending"), memory(10L, "approved"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        service.approveGlobal(10L);

        LambdaUpdateWrapper<GlobalMemory> update = captureUpdate(globalMemoryMapper);
        assertTrue(update.getSqlSet().contains("version = version + 1"),
                "审核必须递增 version：" + update.getSqlSet());
        verify(vectorSyncOutbox).enqueueCurrentState(USER_ID, 10L);
    }

    @Test
    @DisplayName("approve 幂等：已 approved 不入箱")
    void approve_idempotentDoesNotEnqueue() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(11L, "approved"));

        service.approveGlobal(11L);

        verify(vectorSyncOutbox, never()).enqueueCurrentState(anyLong(), anyLong());
    }

    @Test
    @DisplayName("reject：version+1 且入箱一次")
    void reject_enqueues() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(12L, "pending"), memory(12L, "rejected"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        service.rejectGlobal(12L);

        LambdaUpdateWrapper<GlobalMemory> update = captureUpdate(globalMemoryMapper);
        assertTrue(update.getSqlSet().contains("version = version + 1"));
        verify(vectorSyncOutbox).enqueueCurrentState(USER_ID, 12L);
    }

    @Test
    @DisplayName("update：写内容并 version+1，随后入箱")
    void update_enqueues() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(13L, "approved"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);
        GlobalMemoryUpdateRequest request = new GlobalMemoryUpdateRequest();
        request.setContent("新内容");
        request.setCategory("habit");

        service.updateGlobal(13L, request);

        LambdaUpdateWrapper<GlobalMemory> update = captureUpdate(globalMemoryMapper);
        assertTrue(update.getSqlSet().contains("version = version + 1"));
        assertTrue(update.getSqlSet().contains("content"));
        assertTrue(update.getParamNameValuePairs().containsValue("新内容"));
        verify(vectorSyncOutbox).enqueueCurrentState(USER_ID, 13L);
    }

    @Test
    @DisplayName("update（学习反馈开启）：内容变化应用 memory_edited，默认关闭不改变旧行为")
    void update_applies_memory_edited_only_when_learning_enabled() {
        GlobalMemory existing = memory(17L, "approved");
        existing.setContent("旧内容");
        existing.setUtilityScore(new BigDecimal("0.500"));
        existing.setContradictCount(0);
        existing.setConfirmCount(0);
        existing.setConfidence("high");
        when(globalMemoryMapper.selectOne(any())).thenReturn(existing);
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);
        ReflectionTestUtils.setField(service, "learningFeedbackEnabled", true);

        GlobalMemoryUpdateRequest request = new GlobalMemoryUpdateRequest();
        request.setContent("编辑后的新内容");
        service.updateGlobal(17L, request);

        LambdaUpdateWrapper<GlobalMemory> update = captureUpdate(globalMemoryMapper);
        assertTrue(update.getSqlSet().contains("utility_score"), "编辑应写入效用分：" + update.getSqlSet());
        assertTrue(update.getParamNameValuePairs().containsValue(new BigDecimal("0.300")),
                "0.500 - 0.200 应为 0.300：" + update.getParamNameValuePairs());
        assertTrue(update.getParamNameValuePairs().containsValue(1), "contradict_count 应 +1");
        assertTrue(update.getParamNameValuePairs().containsValue("medium"), "confidence 应降一档");
        assertTrue(update.getParamNameValuePairs().containsValue(false), "verified 应为 false");
        assertEquals(true, update.getSqlSet().contains("version = version + 1"));
    }

    @Test
    @DisplayName("update（学习反馈关闭）：内容变化不触碰效用列")
    void update_keeps_legacy_behavior_when_learning_disabled() {
        GlobalMemory existing = memory(18L, "approved");
        existing.setContent("旧内容");
        existing.setUtilityScore(new BigDecimal("0.800"));
        when(globalMemoryMapper.selectOne(any())).thenReturn(existing);
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        GlobalMemoryUpdateRequest request = new GlobalMemoryUpdateRequest();
        request.setContent("编辑后的新内容");
        service.updateGlobal(18L, request);

        LambdaUpdateWrapper<GlobalMemory> update = captureUpdate(globalMemoryMapper);
        assertTrue(!update.getSqlSet().contains("utility_score"),
                "开关关闭时不得改写效用列：" + update.getSqlSet());
    }

    @Test
    @DisplayName("delete：soft delete 并 version+1，随后入箱")
    void delete_enqueues() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(14L, "approved"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        service.deleteGlobal(14L);

        LambdaUpdateWrapper<GlobalMemory> update = captureUpdate(globalMemoryMapper);
        assertTrue(update.getSqlSet().contains("version = version + 1"));
        assertTrue(update.getParamNameValuePairs().containsValue(Boolean.TRUE), "必须软删除");
        verify(vectorSyncOutbox).enqueueCurrentState(USER_ID, 14L);
    }

    @Test
    @DisplayName("create：approved 新行入箱（version 初始 1）")
    void create_enqueues() {
        when(globalMemoryMapper.insert(any(GlobalMemory.class))).thenAnswer(invocation -> {
            GlobalMemory inserted = invocation.getArgument(0);
            inserted.setId(15L);
            return 1;
        });
        GlobalMemoryCreateRequest request = new GlobalMemoryCreateRequest();
        request.setCategory("preference");
        request.setContent("喜欢深色主题");

        service.createGlobal(request);

        verify(vectorSyncOutbox).enqueueCurrentState(USER_ID, 15L);
    }

    @Test
    @DisplayName("入箱失败必须向上抛出（触发业务事务回滚，不静默跳过同步）")
    void enqueueFailurePropagates() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(16L, "pending"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);
        Mockito.doThrow(new IllegalStateException("outbox down"))
                .when(vectorSyncOutbox).enqueueCurrentState(USER_ID, 16L);

        assertThrows(IllegalStateException.class, () -> service.approveGlobal(16L));
    }
}
