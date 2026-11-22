package com.verbot.event.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.event.dto.CallbackEventBatchRequest;
import com.verbot.event.dto.CallbackEventBatchResponse;
import com.verbot.event.dto.CallbackEventItem;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionStatus;

import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link EventIngestService} 单元测试（WB-3b · AG-6 D5/D9）：
 * 批次校验、16KB/256KB/条数上限、关键单批事务、best_effort 部分成功、幂等 duplicate。
 */
@ExtendWith(MockitoExtension.class)
class EventIngestServiceTest {

    @Mock
    private EventStore eventStore;

    @Mock
    private PlatformTransactionManager transactionManager;

    @Mock
    private TransactionStatus transactionStatus;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private EventIngestService service;

    private final AtomicLong seq = new AtomicLong();

    @BeforeEach
    void setUp() {
        service = new EventIngestService(eventStore, objectMapper, transactionManager);
        lenient().when(eventStore.isEnvelopeEnabled()).thenReturn(true);
        lenient().when(transactionManager.getTransaction(any())).thenReturn(transactionStatus);
        lenient().when(eventStore.resolveTaskScope(anyLong())).thenAnswer(invocation -> {
            Long taskId = invocation.getArgument(0);
            return new EventStore.TaskScope(taskId, "s-1", 1L, 5L);
        });
        lenient().when(eventStore.append(any())).thenAnswer(invocation -> {
            EventStore.AppendCommand command = invocation.getArgument(0);
            long value = seq.incrementAndGet();
            return new EventStore.AppendResult("evt-" + String.format("%032x", value),
                    command.scope().streamId(), value, false);
        });
    }

    /** 覆盖 append 默认答案时用 doXxx 形式：避免 when(mock.method(any())) 触发已注册答案。 */
    private void onAppend(org.mockito.stubbing.Answer<EventStore.AppendResult> answer) {
        org.mockito.Mockito.doAnswer(answer).when(eventStore).append(any());
    }

    private static CallbackEventItem item(String eventType, String semanticKey) {
        CallbackEventItem item = new CallbackEventItem();
        item.setEventType(eventType);
        item.setTaskId(42L);
        item.setSemanticKey(semanticKey);
        // 覆盖登记表中所有必填键的公共超集：各事件类型校验只取自己需要的那几个
        item.setPayload(new java.util.LinkedHashMap<>(Map.ofEntries(
                Map.entry("step_order", 1),
                Map.entry("status", "done"),
                Map.entry("tool", "file_write"),
                Map.entry("tool_call_id", "call-1"),
                Map.entry("mode", "write"),
                Map.entry("request_id", "req-1"),
                Map.entry("decision", "allow_once"),
                Map.entry("risk", "write"),
                Map.entry("card_id", "clarify-42-1"),
                Map.entry("round", 1),
                Map.entry("message_id", 900L),
                Map.entry("decision_kind", "answer"),
                Map.entry("client_message_id", "c-1"),
                Map.entry("queue_id", "q-1"),
                Map.entry("accepted", true),
                Map.entry("at_step", 2),
                Map.entry("reason_code", "ok"),
                Map.entry("completed", true),
                Map.entry("blockers_count", 0),
                Map.entry("thread_id", "t-1"),
                Map.entry("node", "plan"),
                Map.entry("interrupted", true),
                Map.entry("resume_kind", "plan"),
                Map.entry("recovery_id", "rec-1"),
                Map.entry("divergences", 0),
                Map.entry("phase", "execute"),
                Map.entry("error_code", "E1"),
                Map.entry("error_class", "RuntimeException"),
                Map.entry("message_chars", 10),
                Map.entry("message_sha256", "abc"),
                Map.entry("content_chars", 10),
                Map.entry("content_sha256", "abc"),
                Map.entry("content_origin", "conversation_log"),
                Map.entry("notification_id", 1L),
                Map.entry("notification_type", "task_done"),
                Map.entry("input_tokens", 1),
                Map.entry("output_tokens", 2),
                Map.entry("llm_calls", 1),
                Map.entry("is_estimated", false),
                Map.entry("output_id", 1L),
                Map.entry("file_name", "a.txt"),
                Map.entry("plan_hash", "ph-1"),
                Map.entry("reason", "terminal_state"),
                Map.entry("requested_status", "done"),
                Map.entry("message_kind", "clarify_card"))));
        return item;
    }

    private static CallbackEventBatchRequest batch(String mode, CallbackEventItem... items) {
        CallbackEventBatchRequest request = new CallbackEventBatchRequest();
        request.setMode(mode);
        request.setEvents(List.of(items));
        return request;
    }

    @Test
    @DisplayName("critical：单批单事务，2 条事件按顺序分配 seq 并全部 accepted")
    void criticalBatch_acceptsAllInOrder() {
        CallbackEventBatchResponse response = service.ingest(batch(null,
                item("verification_result", "verify:42:run-1:1:call-1:write"),
                item("permission_decided", "permission:42:req-1:decided")));

        assertEquals("critical", response.getMode());
        assertEquals(2, response.getAccepted());
        assertEquals(0, response.getDuplicates());
        assertEquals(0, response.getRejected());
        assertEquals(1L, response.getEvents().get(0).getStreamSeq());
        assertEquals(2L, response.getEvents().get(1).getStreamSeq());
        verify(transactionManager, times(1)).commit(transactionStatus);
    }

    @Test
    @DisplayName("重复 event_id：store 返回 duplicate → 计入 duplicates，不重复写")
    void duplicateEventId_countedSeparately() {
        onAppend(invocation -> new EventStore.AppendResult(
                "evt-0123456789abcdef0123456789abcdef", "session:s-1", 7L, true));

        CallbackEventBatchResponse response = service.ingest(batch("critical",
                item("permission_decided", "permission:42:req-1:decided")));

        assertEquals(0, response.getAccepted());
        assertEquals(1, response.getDuplicates());
        assertEquals(7L, response.getEvents().get(0).getStreamSeq());
    }

    @Test
    @DisplayName("未登记事件类型 → 40001，整批未进入事务")
    void unknownEventType_rejected() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.ingest(batch(null, item("not_registered", "x"))));
        assertEquals(40001, ex.getCode());
        verify(transactionManager, times(0)).getTransaction(any());
    }

    @Test
    @DisplayName("单事件 payload >16KB → 40001（不静默截断）")
    void payloadOver16KB_rejected() {
        CallbackEventItem item = item("error_raised", "error:42:run-1:execute:RuntimeException:abc");
        item.setPayload(Map.of("phase", "execute", "error_code", "E1", "error_class", "RuntimeException",
                "message_chars", 20000, "message_sha256", "abc", "blob", "x".repeat(17000)));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.ingest(batch(null, item)));
        assertEquals(40001, ex.getCode());
        assertTrue(ex.getMessage().contains("16384"));
    }

    @Test
    @DisplayName("批次超过 64 条 → 40001")
    void batchTooLarge_rejected() {
        List<CallbackEventItem> items = new ArrayList<>();
        for (int i = 0; i < 65; i++) {
            items.add(item("permission_decided", "permission:42:req-" + i + ":decided"));
        }
        CallbackEventBatchRequest request = new CallbackEventBatchRequest();
        request.setEvents(items);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.ingest(request));
        assertEquals(40001, ex.getCode());
    }

    @Test
    @DisplayName("best_effort 含关键事件 → 40001（只允许非关键）")
    void bestEffortWithCritical_rejected() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.ingest(batch("best_effort",
                        item("permission_decided", "permission:42:req-1:decided"))));
        assertEquals(40001, ex.getCode());
    }

    @Test
    @DisplayName("best_effort：部分失败 → 200 + accepted/rejected，逐事件独立事务")
    void bestEffort_partialSuccess() {
        onAppend(invocation -> {
            EventStore.AppendCommand command = invocation.getArgument(0);
            if ("notification_sent".equals(command.eventType())) {
                throw new IllegalStateException("db down");
            }
            long value = seq.incrementAndGet();
            return new EventStore.AppendResult("evt-" + String.format("%032x", value),
                    command.scope().streamId(), value, false);
        });

        CallbackEventBatchResponse response = service.ingest(batch("best_effort",
                item("notification_sent", "notification:1"),
                item("cost_summarized", "cost:42:req-1")));

        assertEquals(1, response.getAccepted());
        assertEquals(1, response.getRejected());
        assertEquals("notification_sent", response.getEvents().get(0).getEventType());
        assertEquals("rejected", response.getEvents().get(0).getStatus());
        assertEquals("accepted", response.getEvents().get(1).getStatus());
        verify(transactionManager, times(2)).getTransaction(any());
    }

    @Test
    @DisplayName("任务不存在 → 40001，critical 整批回滚（rollback 被调用）")
    void missingTask_rollsBackWholeBatch() {
        when(eventStore.resolveTaskScope(anyLong())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.ingest(batch(null, item("permission_decided", "permission:42:req-1:decided"))));

        assertEquals(40001, ex.getCode());
        verify(transactionManager).rollback(transactionStatus);
        verify(transactionManager, times(0)).commit(any());
    }

    @Test
    @DisplayName("未知 schema 主版本 → 40001")
    void unsupportedSchemaVersion_rejected() {
        CallbackEventItem item = item("permission_decided", "permission:42:req-1:decided");
        item.setSchemaVersion(2);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.ingest(batch(null, item)));
        assertEquals(40001, ex.getCode());
    }

    @Test
    @DisplayName("event_id 与 semantic_key 都缺 → 40001；event_id 格式非法 → 40001")
    void eventIdAndSemanticKeyValidation() {
        CallbackEventItem noKey = item("permission_decided", null);
        BusinessException ex1 = assertThrows(BusinessException.class,
                () -> service.ingest(batch(null, noKey)));
        assertEquals(40001, ex1.getCode());

        CallbackEventItem badId = item("permission_decided", null);
        badId.setEventId("evt-XYZ");
        BusinessException ex2 = assertThrows(BusinessException.class,
                () -> service.ingest(batch(null, badId)));
        assertEquals(40001, ex2.getCode());
    }

    @Test
    @DisplayName("写入失败（关键事件）→ 异常透传整批回滚，不发 200")
    void criticalWriteFailure_rollsBack() {
        org.mockito.Mockito.doThrow(new IllegalStateException("db down"))
                .when(eventStore).append(any());

        assertThrows(IllegalStateException.class,
                () -> service.ingest(batch(null,
                        item("permission_decided", "permission:42:req-1:decided"))));
        verify(transactionManager).rollback(transactionStatus);
    }
}