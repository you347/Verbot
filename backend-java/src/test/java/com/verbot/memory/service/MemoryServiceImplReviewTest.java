package com.verbot.memory.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.AbstractWrapper;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.memory.dto.request.GlobalMemoryCreateRequest;
import com.verbot.memory.dto.response.GlobalMemoryItem;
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
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-09J 全局记忆审核：服务层单元测试（纯 Mockito）。
 *
 * <p>覆盖：普通列表/召回 only approved、pending 列表筛选、approve/reject 状态迁移与审计字段、
 * 重复审核幂等、跨状态拒绝 40001、越权 40401、手动添加默认 approved、旧行（review_status=NULL）
 * 兼容为 approved。</p>
 */
@ExtendWith(MockitoExtension.class)
class MemoryServiceImplReviewTest {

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

    private static GlobalMemory memory(long id, String reviewStatus) {
        GlobalMemory memory = new GlobalMemory();
        memory.setId(id);
        memory.setUserId(USER_ID);
        memory.setCategory("preference");
        memory.setContent("记忆-" + id);
        memory.setSource("ai_extracted");
        memory.setReviewStatus(reviewStatus);
        memory.setIsDeleted(false);
        memory.setCreatedAt(LocalDateTime.of(2026, 11, 28, 9, 0));
        return memory;
    }

    @SuppressWarnings("unchecked")
    private static Wrapper<GlobalMemory> captureQuery(GlobalMemoryMapper mapper) {
        ArgumentCaptor<Wrapper<GlobalMemory>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(mapper).selectCount(captor.capture());
        return captor.getValue();
    }

    private static boolean hasParam(Wrapper<GlobalMemory> wrapper, Object value) {
        return ((AbstractWrapper<?, ?, ?>) wrapper).getParamNameValuePairs().containsValue(value);
    }

    // ------------------------------------------------------------------
    // 列表：approved-only / pending 审核区
    // ------------------------------------------------------------------

    @Test
    @DisplayName("普通列表：强制 review_status=approved（pending 不出现）")
    void listGlobal_filtersApproved() {
        GlobalMemory approved = memory(1L, "approved");
        when(globalMemoryMapper.selectCount(any())).thenReturn(1L);
        when(globalMemoryMapper.selectList(any())).thenReturn(List.of(approved));

        PageResult<GlobalMemoryItem> page = service.listGlobal(null, 1, 20);

        Wrapper<GlobalMemory> wrapper = captureQuery(globalMemoryMapper);
        assertTrue(wrapper.getSqlSegment().contains("review_status"),
                "普通列表必须按 review_status 过滤：" + wrapper.getSqlSegment());
        assertTrue(hasParam(wrapper, "approved"), "普通列表只允许 approved");
        assertEquals(1, page.getRecords().size());
        assertEquals("approved", page.getRecords().get(0).getReviewStatus());
    }

    @Test
    @DisplayName("审核区列表：只查 pending，返回 review_status=pending")
    void listPendingGlobal_filtersPending() {
        GlobalMemory pending = memory(2L, "pending");
        when(globalMemoryMapper.selectCount(any())).thenReturn(1L);
        when(globalMemoryMapper.selectList(any())).thenReturn(List.of(pending));

        PageResult<GlobalMemoryItem> page = service.listPendingGlobal(1, 20);

        Wrapper<GlobalMemory> wrapper = captureQuery(globalMemoryMapper);
        assertTrue(wrapper.getSqlSegment().contains("review_status"),
                "审核区必须按 review_status 过滤：" + wrapper.getSqlSegment());
        assertTrue(hasParam(wrapper, "pending"), "审核区只允许 pending");
        assertEquals(1, page.getRecords().size());
        assertEquals("pending", page.getRecords().get(0).getReviewStatus());
    }

    // ------------------------------------------------------------------
    // 审核决定
    // ------------------------------------------------------------------

    @Test
    @DisplayName("approve：pending → approved，写 approved_by/approved_at")
    void approve_pending_setsApproved() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(10L, "pending"), memory(10L, "approved"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        GlobalMemoryItem item = service.approveGlobal(10L);

        assertEquals("approved", item.getReviewStatus());
        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<GlobalMemory>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(globalMemoryMapper).update(isNull(), captor.capture());
        LambdaUpdateWrapper<GlobalMemory> update = (LambdaUpdateWrapper<GlobalMemory>) captor.getValue();
        assertTrue(update.getSqlSegment().contains("review_status"),
                "状态迁移必须以 pending 为前置条件：" + update.getSqlSegment());
        assertTrue(update.getSqlSet().contains("review_status"),
                "UPDATE 必须写 review_status：" + update.getSqlSet());
        assertTrue(update.getSqlSet().contains("approved_by"), "approve 必须写审核人");
        assertTrue(update.getSqlSet().contains("approved_at"), "approve 必须写审核时间");
        assertTrue(update.getParamNameValuePairs().containsValue(USER_ID), "approved_by 必须是当前用户");
    }

    @Test
    @DisplayName("approve 幂等：已 approved 再 approve → 200 原值，不再写库")
    void approve_alreadyApproved_isIdempotent() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(11L, "approved"));

        GlobalMemoryItem item = service.approveGlobal(11L);

        assertEquals("approved", item.getReviewStatus());
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("reject：pending → rejected，写审核人但不写 approved_at")
    void reject_pending_setsRejected() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(12L, "pending"), memory(12L, "rejected"));
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        GlobalMemoryItem item = service.rejectGlobal(12L);

        assertEquals("rejected", item.getReviewStatus());
        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<GlobalMemory>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(globalMemoryMapper).update(isNull(), captor.capture());
        LambdaUpdateWrapper<GlobalMemory> update = (LambdaUpdateWrapper<GlobalMemory>) captor.getValue();
        assertTrue(update.getSqlSet().contains("review_status"), "reject 必须写 review_status");
        assertTrue(hasParam(update, "rejected"), "reject 目标态必须是 rejected");
    }

    @Test
    @DisplayName("reject 幂等：已 rejected 再 reject → 200 原值，不再写库")
    void reject_alreadyRejected_isIdempotent() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(13L, "rejected"));

        GlobalMemoryItem item = service.rejectGlobal(13L);

        assertEquals("rejected", item.getReviewStatus());
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("跨状态：approved 再 reject → 40001，不改写")
    void reject_approved_isRejected() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(14L, "approved"));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.rejectGlobal(14L));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("越权：他人/不存在记忆 → 40401，不泄露存在性")
    void approve_notOwned_is404() {
        when(globalMemoryMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.approveGlobal(99L));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }

    // ------------------------------------------------------------------
    // 手动添加 / 旧行兼容
    // ------------------------------------------------------------------

    @Test
    @DisplayName("手动添加：默认 approved，审核人=当前用户")
    void createGlobal_defaultApproved() {
        when(globalMemoryMapper.insert(any(GlobalMemory.class))).thenAnswer(invocation -> {
            GlobalMemory inserted = invocation.getArgument(0);
            inserted.setId(31L);
            return 1;
        });
        GlobalMemoryCreateRequest request = new GlobalMemoryCreateRequest();
        request.setCategory("preference");
        request.setContent("喜欢深色主题");

        GlobalMemoryItem item = service.createGlobal(request);

        assertEquals("approved", item.getReviewStatus());
        ArgumentCaptor<GlobalMemory> captor = ArgumentCaptor.forClass(GlobalMemory.class);
        verify(globalMemoryMapper).insert(captor.capture());
        assertEquals("approved", captor.getValue().getReviewStatus());
        assertEquals(USER_ID, captor.getValue().getApprovedBy());
        assertNotNull(captor.getValue().getApprovedAt());
    }

    @Test
    @DisplayName("旧行兼容：review_status=NULL 的历史行按 approved 读出，且可安全重复 approve")
    void legacyNullStatus_isTreatedAsApproved() {
        GlobalMemory legacy = memory(20L, null);
        when(globalMemoryMapper.selectOne(any())).thenReturn(legacy);

        GlobalMemoryItem item = service.approveGlobal(20L);

        assertEquals("approved", item.getReviewStatus(), "旧行（NULL）必须兼容为 approved");
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }
}