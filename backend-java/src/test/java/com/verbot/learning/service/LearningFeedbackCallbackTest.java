package com.verbot.learning.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningFeedbackData;
import com.verbot.learning.dto.LearningFeedbackItem;
import com.verbot.learning.dto.LearningFeedbackRejectedItem;
import com.verbot.learning.dto.LearningFeedbackRequest;
import com.verbot.learning.entity.MemoryFeedback;
import com.verbot.learning.mapper.MemoryFeedbackMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * LA-1 / LA-05：记忆学习反馈回调（{@code POST /api/v1/callback/learning/feedback}）单测。
 *
 * <p>纯 Mockito（不连 MySQL）：覆盖未审核/已删除/跨用户共享记忆拒绝、越权 task/agent 拒绝、
 * |delta| &gt; 0.3 拒绝、重复请求幂等、memory_feedback 行字段、global_memories 字段/版本更新。</p>
 */
@ExtendWith(MockitoExtension.class)
class LearningFeedbackCallbackTest {

    private static final long USER_ID = 7L;

    private static final long TASK_ID = 1001L;

    private static final long AGENT_ID = 3L;

    private static final long MEMORY_ID = 55L;

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private GlobalMemoryMapper globalMemoryMapper;

    @Mock
    private MemoryFeedbackMapper memoryFeedbackMapper;

    private LearningFeedbackService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, GlobalMemory.class);
    }

    @BeforeEach
    void setUp() {
        service = new LearningFeedbackService(taskMapper, globalMemoryMapper, memoryFeedbackMapper);
    }

    private static Task task() {
        Task task = new Task();
        task.setId(TASK_ID);
        task.setUserId(USER_ID);
        task.setAgentId(AGENT_ID);
        task.setIsDeleted(0);
        return task;
    }

    private static GlobalMemory memory(long id, long userId, String reviewStatus, boolean deleted) {
        GlobalMemory memory = new GlobalMemory();
        memory.setId(id);
        memory.setUserId(userId);
        memory.setCategory("preference");
        memory.setContent("共享记忆正文");
        memory.setSource("ai_extracted");
        memory.setReviewStatus(reviewStatus);
        memory.setIsDeleted(deleted);
        memory.setVersion(4);
        memory.setConfidence("high");
        memory.setUtilityScore(new BigDecimal("0.500"));
        memory.setUseCount(2);
        memory.setConfirmCount(0);
        memory.setContradictCount(0);
        memory.setVerified(false);
        memory.setCreatedAt(LocalDateTime.of(2026, 12, 20, 9, 0));
        return memory;
    }

    private static LearningFeedbackRequest request(String signal, LearningFeedbackItem... items) {
        LearningFeedbackRequest request = new LearningFeedbackRequest();
        request.setTaskId(TASK_ID);
        request.setRunId("run-1");
        request.setAgentId(AGENT_ID);
        request.setSignal(signal);
        request.setItems(new ArrayList<>(List.of(items)));
        return request;
    }

    private static LearningFeedbackItem item(String type, long memoryId, String delta) {
        LearningFeedbackItem item = new LearningFeedbackItem();
        item.setMemoryType(type);
        item.setMemoryId(memoryId);
        item.setDelta(delta == null ? null : new BigDecimal(delta));
        return item;
    }

    @Test
    @DisplayName("正常：应用 delta、写 memory_feedback 审计行、更新 global_memories 且 version+1")
    @SuppressWarnings("unchecked")
    void appliesDeltaWritesLedgerAndUpdatesVersion() {
        GlobalMemory existing = memory(MEMORY_ID, USER_ID, "approved", false);
        existing.setConfirmCount(1);
        when(taskMapper.selectById(TASK_ID)).thenReturn(task());
        when(globalMemoryMapper.selectOne(any())).thenReturn(existing);
        when(memoryFeedbackMapper.insertIgnore(any())).thenReturn(1);
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);

        LearningFeedbackData data = service.handleFeedback(
                request("task_reused_success", item("global_memory", MEMORY_ID, "0.08")));

        assertEquals(1, data.getApplied());
        assertTrue(data.getRejected().isEmpty());

        ArgumentCaptor<MemoryFeedback> ledgerCaptor = ArgumentCaptor.forClass(MemoryFeedback.class);
        verify(memoryFeedbackMapper).insertIgnore(ledgerCaptor.capture());
        MemoryFeedback ledger = ledgerCaptor.getValue();
        assertEquals(USER_ID, ledger.getUserId());
        assertEquals(TASK_ID, ledger.getTaskId());
        assertEquals("run-1", ledger.getRunId());
        assertEquals(AGENT_ID, ledger.getAgentId());
        assertEquals("global_memory", ledger.getMemoryType());
        assertEquals(MEMORY_ID, ledger.getMemoryId());
        assertEquals("task_reused_success", ledger.getSignal());
        assertEquals(0, new BigDecimal("0.080").compareTo(ledger.getDelta()));
        assertEquals(0, new BigDecimal("0.580").compareTo(ledger.getUtilityAfter()));
        assertNotNull(ledger.getCreatedAt());

        ArgumentCaptor<Wrapper<GlobalMemory>> wrapperCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(globalMemoryMapper).update(isNull(), wrapperCaptor.capture());
        LambdaUpdateWrapper<GlobalMemory> update = (LambdaUpdateWrapper<GlobalMemory>) wrapperCaptor.getValue();
        String sqlSet = update.getSqlSet();
        assertTrue(sqlSet.contains("utility_score"), sqlSet);
        assertTrue(sqlSet.contains("use_count"), sqlSet);
        assertTrue(sqlSet.contains("last_used_at"), sqlSet);
        assertTrue(sqlSet.contains("confirm_count"), sqlSet);
        assertTrue(sqlSet.contains("contradict_count"), sqlSet);
        assertTrue(sqlSet.contains("verified"), sqlSet);
        assertTrue(sqlSet.contains("confidence"), sqlSet);
        assertTrue(sqlSet.contains("version"), sqlSet);
        assertTrue(update.getSqlSegment().contains("version"), "乐观锁必须带 version 条件");
        assertTrue(update.getParamNameValuePairs().values().stream()
                .anyMatch(v -> v instanceof BigDecimal bd && bd.compareTo(new BigDecimal("0.580")) == 0),
                "utility_score 应写 0.580");
        assertTrue(update.getParamNameValuePairs().containsValue(5), "version 必须 +1 到 5");
        assertTrue(update.getParamNameValuePairs().containsValue(3), "use_count 必须 +1 到 3");
        assertTrue(update.getParamNameValuePairs().containsValue(2), "confirm_count 必须 +1 到 2");
        assertTrue(update.getParamNameValuePairs().containsValue(true), "verified 字段应被写入");
        assertTrue(update.getParamNameValuePairs().containsValue("high"), "confidence 保持 high");
    }

    @Test
    @DisplayName("未审核（pending/rejected）共享记忆被拒，不写账本不更新")
    void rejectsNotApprovedSharedMemory() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(task());
        when(globalMemoryMapper.selectOne(any()))
                .thenReturn(memory(56L, USER_ID, "pending", false),
                        memory(57L, USER_ID, "rejected", false));

        LearningFeedbackData data = service.handleFeedback(request("task_verified_success",
                item("global_memory", 56L, "0.05"), item("global_memory", 57L, "0.05")));

        assertEquals(0, data.getApplied());
        assertEquals(2, data.getRejected().size());
        assertEquals("NOT_APPROVED", data.getRejected().get(0).getReasonCode());
        assertEquals("NOT_APPROVED", data.getRejected().get(1).getReasonCode());
        verify(memoryFeedbackMapper, never()).insertIgnore(any());
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("已删除 / 跨用户共享记忆被拒（DELETED / NOT_FOUND），不泄露存在性")
    void rejectsDeletedAndCrossUserMemory() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(task());
        when(globalMemoryMapper.selectOne(any()))
                .thenReturn(memory(58L, USER_ID, "approved", true),
                        memory(59L, 999L, "approved", false));

        LearningFeedbackData data = service.handleFeedback(request("task_failed",
                item("global_memory", 58L, "-0.03"), item("global_memory", 59L, "-0.03")));

        assertEquals(0, data.getApplied());
        List<String> reasons = data.getRejected().stream()
                .map(LearningFeedbackRejectedItem::getReasonCode).toList();
        assertEquals(List.of("DELETED", "NOT_FOUND"), reasons);
        verify(memoryFeedbackMapper, never()).insertIgnore(any());
        verify(globalMemoryMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("|delta| > 0.3 / 私有记忆类型 / 未知类型 按项拒绝")
    void rejectsDeltaOutOfRangeAndUnsupportedTypes() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(task());

        LearningFeedbackData data = service.handleFeedback(request("explicit_positive",
                item("global_memory", 60L, "0.31"),
                item("global_memory", 61L, "-0.301"),
                item("agent_memory", 62L, "0.10"),
                item("other_memory", 63L, "0.10")));

        assertEquals(0, data.getApplied());
        assertEquals(List.of("DELTA_OUT_OF_RANGE", "DELTA_OUT_OF_RANGE",
                        "UNSUPPORTED_MEMORY_TYPE", "INVALID_MEMORY_TYPE"),
                data.getRejected().stream().map(LearningFeedbackRejectedItem::getReasonCode).toList());
        verify(globalMemoryMapper, never()).selectOne(any());
        verify(memoryFeedbackMapper, never()).insertIgnore(any());
    }

    @Test
    @DisplayName("重复请求幂等：唯一键命中（insertIgnore=0）不重复应用、不报错")
    void duplicateRequestIsIdempotent() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(task());
        when(globalMemoryMapper.selectOne(any())).thenReturn(memory(MEMORY_ID, USER_ID, "approved", false));
        when(memoryFeedbackMapper.insertIgnore(any())).thenReturn(1).thenReturn(0);
        when(globalMemoryMapper.update(isNull(), any())).thenReturn(1);
        LearningFeedbackRequest req = request("task_verified_success",
                item("global_memory", MEMORY_ID, "0.05"));

        LearningFeedbackData first = service.handleFeedback(req);
        LearningFeedbackData second = service.handleFeedback(req);

        assertEquals(1, first.getApplied());
        assertEquals(0, second.getApplied());
        assertTrue(second.getRejected().isEmpty());
        verify(memoryFeedbackMapper, times(2)).insertIgnore(any());
        verify(globalMemoryMapper, times(1)).update(isNull(), any());
    }

    @Test
    @DisplayName("越权：任务不存在 404、agent 与任务不匹配 403、非法 signal 40001")
    void rejectsUnauthorizedTaskAndInvalidSignal() {
        when(taskMapper.selectById(TASK_ID)).thenReturn(null);
        BusinessException notFound = assertThrows(BusinessException.class,
                () -> service.handleFeedback(request("task_failed", item("global_memory", MEMORY_ID, "-0.03"))));
        assertEquals(ResultCode.NOT_FOUND.getCode(), notFound.getCode());

        when(taskMapper.selectById(TASK_ID)).thenReturn(task());
        LearningFeedbackRequest wrongAgent = request("task_failed", item("global_memory", MEMORY_ID, "-0.03"));
        wrongAgent.setAgentId(999L);
        BusinessException forbidden = assertThrows(BusinessException.class,
                () -> service.handleFeedback(wrongAgent));
        assertEquals(ResultCode.FORBIDDEN.getCode(), forbidden.getCode());

        LearningFeedbackRequest badSignal = request("not_a_signal", item("global_memory", MEMORY_ID, "0.01"));
        BusinessException invalid = assertThrows(BusinessException.class,
                () -> service.handleFeedback(badSignal));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), invalid.getCode());

        LearningFeedbackRequest emptyItems = request("task_failed");
        BusinessException empty = assertThrows(BusinessException.class,
                () -> service.handleFeedback(emptyItems));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), empty.getCode());
    }

    @Test
    @DisplayName("公式：clamp、contradict>=1 降档、>=2 置 low、verified 需要 confirm>=2 且大于反证")
    void computesUtilityCountsConfidenceAndVerified() {
        GlobalMemory high = memory(MEMORY_ID, USER_ID, "approved", false);
        high.setConfirmCount(1);
        high.setContradictCount(0);
        high.setConfidence("high");
        LearningFeedbackService.AppliedUtility confirmed =
                LearningFeedbackService.computeApplied(high, "explicit_positive", new BigDecimal("0.12"));
        assertEquals(0, new BigDecimal("0.620").compareTo(confirmed.utility()));
        assertEquals(2, confirmed.confirmCount());
        assertEquals(0, confirmed.contradictCount());
        assertTrue(confirmed.verified());
        assertEquals("high", confirmed.confidence());

        high.setConfirmCount(1);
        high.setContradictCount(0);
        LearningFeedbackService.AppliedUtility firstContradict =
                LearningFeedbackService.computeApplied(high, "task_failed", new BigDecimal("-0.03"));
        assertEquals("medium", firstContradict.confidence());
        assertTrue(!firstContradict.verified());

        high.setContradictCount(1);
        LearningFeedbackService.AppliedUtility secondContradict =
                LearningFeedbackService.computeApplied(high, "user_correction", new BigDecimal("-0.15"));
        assertEquals("low", secondContradict.confidence());
        assertEquals(2, secondContradict.contradictCount());

        GlobalMemory low = memory(MEMORY_ID, USER_ID, "approved", false);
        low.setUtilityScore(new BigDecimal("0.950"));
        LearningFeedbackService.AppliedUtility clamped =
                LearningFeedbackService.computeApplied(low, "explicit_positive", new BigDecimal("0.12"));
        assertEquals(0, new BigDecimal("0.950").compareTo(clamped.utility()));
        low.setUtilityScore(new BigDecimal("0.050"));
        LearningFeedbackService.AppliedUtility clampedLow =
                LearningFeedbackService.computeApplied(low, "explicit_negative", new BigDecimal("-0.25"));
        assertEquals(0, new BigDecimal("0.050").compareTo(clampedLow.utility()));
    }
}
