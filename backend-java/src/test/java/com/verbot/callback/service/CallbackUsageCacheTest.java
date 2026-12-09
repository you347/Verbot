package com.verbot.callback.service;

import com.verbot.agent.mapper.AgentMapper;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackUsageRequest;
import com.verbot.callback.entity.LlmUsage;
import com.verbot.callback.mapper.AgentMessageMapper;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.LlmUsageMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.callback.mapper.ToolResultEventMapper;
import com.verbot.callback.mapper.WorkReportMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.output.service.OutputSnapshotStore;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.task.service.TaskRunService;
import com.verbot.task.service.WorkspacePathGuard;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;

/**
 * R-07 usage 新字段回调单测（llm_usage）。
 *
 * <p>钉住：{@code run_id/cached_input_tokens/cache_creation_input_tokens/
 * cache_report_status/tool_cache_hits} 原样落库；未知保持 null（不写 0）；
 * 旧 {@code cache_hits} 缺省仍为 0（保留旧口径，不回填、不混用）；
 * 非法 {@code cache_report_status} 拒绝且不落库。</p>
 */
@ExtendWith(MockitoExtension.class)
class CallbackUsageCacheTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private ConversationLogMapper conversationLogMapper;
    @Mock
    private OutputMapper outputMapper;
    @Mock
    private NotificationMapper notificationMapper;
    @Mock
    private GlobalMemoryMapper globalMemoryMapper;
    @Mock
    private AgentMessageMapper agentMessageMapper;
    @Mock
    private WorkReportMapper workReportMapper;
    @Mock
    private LlmUsageMapper llmUsageMapper;
    @Mock
    private SessionMapper sessionMapper;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private OutputSnapshotStore outputSnapshotStore;
    @Mock
    private CallbackDedupStore callbackDedupStore;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private ToolResultEventMapper toolResultEventMapper;
    @Mock
    private EventStore eventStore;

    private CallbackServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new CallbackServiceImpl(taskMapper, agentMapper, taskStepMapper, conversationLogMapper,
                outputMapper, notificationMapper, globalMemoryMapper,
                agentMessageMapper, workReportMapper, llmUsageMapper, sessionMapper,
                objectMapper, jdbcTemplate, outputSnapshotStore, callbackDedupStore, taskRunService,
                toolResultEventMapper, eventStore, WorkspacePathGuard.defaults());
        lenient().when(callbackDedupStore.claim(any(), any(), any())).thenReturn(true);
    }

    private CallbackUsageRequest request() {
        CallbackUsageRequest request = new CallbackUsageRequest();
        request.setModelName("qwen-plus");
        request.setInputTokens(100);
        request.setOutputTokens(20);
        return request;
    }

    @Test
    @DisplayName("usage 新字段：run_id 去空白、cache 三字段原样落库，tool_cache_hits 透传")
    void usage_newCacheFields_persisted() {
        CallbackUsageRequest request = request();
        request.setRunId("  11111111-2222-3333-4444-555555555555  ");
        request.setCachedInputTokens(64);
        request.setCacheCreationInputTokens(8);
        request.setCacheReportStatus("reported");
        request.setToolCacheHits(3);

        service.callbackUsage(request);

        ArgumentCaptor<LlmUsage> captor = ArgumentCaptor.forClass(LlmUsage.class);
        verify(llmUsageMapper).insert(captor.capture());
        LlmUsage saved = captor.getValue();
        assertEquals("11111111-2222-3333-4444-555555555555", saved.getRunId());
        assertEquals(64, saved.getCachedInputTokens());
        assertEquals(8, saved.getCacheCreationInputTokens());
        assertEquals("reported", saved.getCacheReportStatus());
        assertEquals(3, saved.getToolCacheHits());
        // 旧口径保留：未显式给 cache_hits 时仍是 0（NOT NULL DEFAULT 0），不参与新语义
        assertEquals(0, saved.getCacheHits());
    }

    @Test
    @DisplayName("prefix_hash：64 位 hex 规范化为小写；非法值按 null 落库")
    void usage_prefixHash_normalizedOrNull() {
        CallbackUsageRequest valid = request();
        valid.setPrefixHash("A".repeat(64));
        service.callbackUsage(valid);

        ArgumentCaptor<LlmUsage> first = ArgumentCaptor.forClass(LlmUsage.class);
        verify(llmUsageMapper).insert(first.capture());
        assertEquals("a".repeat(64), first.getValue().getPrefixHash());

        CallbackUsageRequest invalid = request();
        invalid.setPrefixHash("not-a-sha256");
        service.callbackUsage(invalid);

        ArgumentCaptor<LlmUsage> second = ArgumentCaptor.forClass(LlmUsage.class);
        verify(llmUsageMapper, org.mockito.Mockito.times(2)).insert(second.capture());
        assertNull(second.getAllValues().get(1).getPrefixHash());
    }

    @Test
    @DisplayName("usage 缺失 cache 上报：新字段全为 null（不写 0），cache_hits 仍为旧口径 0")
    void usage_missingCacheReport_staysNull() {
        service.callbackUsage(request());

        ArgumentCaptor<LlmUsage> captor = ArgumentCaptor.forClass(LlmUsage.class);
        verify(llmUsageMapper).insert(captor.capture());
        LlmUsage saved = captor.getValue();
        assertNull(saved.getRunId());
        assertNull(saved.getCachedInputTokens());
        assertNull(saved.getCacheCreationInputTokens());
        assertNull(saved.getCacheReportStatus());
        assertNull(saved.getToolCacheHits());
        assertEquals(0, saved.getCacheHits());
    }

    @Test
    @DisplayName("usage cache_report_status 非法 → 50001，且不落库")
    void usage_invalidCacheStatus_rejected() {
        CallbackUsageRequest request = request();
        request.setCacheReportStatus("maybe");

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.callbackUsage(request));

        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
        verify(llmUsageMapper, never()).insert(any(LlmUsage.class));
    }

    @Test
    @DisplayName("usage run_id 超长（>36）：不截断冒充，按 null 落库")
    void usage_runIdTooLong_storedAsNull() {
        CallbackUsageRequest request = request();
        request.setRunId("r".repeat(64));

        service.callbackUsage(request);

        ArgumentCaptor<LlmUsage> captor = ArgumentCaptor.forClass(LlmUsage.class);
        verify(llmUsageMapper).insert(captor.capture());
        assertNull(captor.getValue().getRunId());
    }
}