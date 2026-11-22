package com.verbot.event.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.dto.CallbackEventBatchRequest;
import com.verbot.event.dto.CallbackEventBatchResponse;
import com.verbot.event.dto.CallbackEventItem;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * 批量事件 ingest（{@code POST /api/v1/callback/events}，WB-3b · AG-6 D5/D9）。
 *
 * <p><b>批次语义</b>：</p>
 * <ul>
 *   <li>{@code mode=critical}（缺省）：<b>单批单事务、全有或全无</b>。任何一条校验失败
 *       （未登记类型/缺必填 payload/超限/任务不存在/schema 主版本未知）或写入失败 →
 *       整批回滚并返回 4xx/5xx，Effect 重试整批；重复 {@code event_id} 不算失败
 *       （读回已有 seq，按 duplicate 返回，且<b>不得</b>因重复键回滚业务事务）。</li>
 *   <li>{@code mode=best_effort}：显式开启，逐事件独立事务；响应 200 +
 *       accepted/duplicates/rejected。只允许非关键事件；含关键事件直接 400。</li>
 * </ul>
 *
 * <p><b>失败隔离</b>：事件写入失败只影响回调结果（Effect 重试），不改变 Python 工具
 * 循环（AG-6 §10.5）；Java 自身业务事件走 {@link EventStore#appendBusinessEvent} 同事务。</p>
 */
@Service
public class EventIngestService {

    private static final Logger log = LoggerFactory.getLogger(EventIngestService.class);

    /** 单批最多事件数（WB-3a D5）：超过拒绝，不静默截断。 */
    public static final int MAX_BATCH_EVENTS = 64;

    /** 单事件 payload 上限（UTF-8 字节）。 */
    public static final int MAX_EVENT_PAYLOAD_BYTES = 16 * 1024;

    /** 整批 payload 上限（UTF-8 字节）。 */
    public static final int MAX_BATCH_PAYLOAD_BYTES = 256 * 1024;

    public static final String MODE_CRITICAL = "critical";

    public static final String MODE_BEST_EFFORT = "best_effort";

    private static final Pattern EVENT_ID_PATTERN = Pattern.compile("^evt-[0-9a-f]{32}$");

    private static final int CORRELATION_ID_MAX_CHARS = 64;

    private static final int RUN_ID_MAX_CHARS = 36;

    private static final int SEMANTIC_KEY_MAX_CHARS = 256;

    private static final Set<String> ACTORS = Set.of(
            "user", "agent", "python", "java", "system", "scheduler", "watchdog");

    private final EventStore eventStore;

    private final ObjectMapper objectMapper;

    private final TransactionTemplate transactionTemplate;

    public EventIngestService(EventStore eventStore,
                              ObjectMapper objectMapper,
                              PlatformTransactionManager transactionManager) {
        this.eventStore = eventStore;
        this.objectMapper = objectMapper;
        this.transactionTemplate = new TransactionTemplate(transactionManager);
    }

    /**
     * 校验并写入一批事件。
     *
     * @throws BusinessException 40001（参数/契约校验失败）或 50001（写入失败，整批回滚）
     */
    public CallbackEventBatchResponse ingest(CallbackEventBatchRequest request) {
        if (!eventStore.isEnvelopeEnabled()) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR,
                    "事件日志 canonical 写入已关闭（verbot.eventlog.write.envelope=false）");
        }
        String mode = resolveMode(request);
        List<ValidatedEvent> events = validate(request, mode);
        return MODE_BEST_EFFORT.equals(mode) ? ingestBestEffort(events) : ingestCritical(events);
    }

    // ---------------------------------------------------------------------
    // critical：单批单事务，全有或全无
    // ---------------------------------------------------------------------

    private CallbackEventBatchResponse ingestCritical(List<ValidatedEvent> events) {
        CallbackEventBatchResponse response = CallbackEventBatchResponse.of(MODE_CRITICAL);
        transactionTemplate.executeWithoutResult(status -> {
            Map<Long, EventStore.TaskScope> scopes = new HashMap<>();
            for (ValidatedEvent event : events) {
                EventStore.TaskScope scope = resolveScope(event.taskId(), scopes);
                EventStore.AppendResult result = eventStore.append(toCommand(scope, event));
                response.addResult(toResult(result, event));
            }
        });
        log.info("批量事件写入完成（critical）：accepted={} duplicates={}",
                response.getAccepted(), response.getDuplicates());
        return response;
    }

    // ---------------------------------------------------------------------
    // best_effort：逐事件独立事务（仅非关键事件）
    // ---------------------------------------------------------------------

    private CallbackEventBatchResponse ingestBestEffort(List<ValidatedEvent> events) {
        CallbackEventBatchResponse response = CallbackEventBatchResponse.of(MODE_BEST_EFFORT);
        for (ValidatedEvent event : events) {
            try {
                EventStore.AppendResult result = transactionTemplate.execute(status -> {
                    EventStore.TaskScope scope = resolveScope(event.taskId(), new HashMap<>());
                    return eventStore.append(toCommand(scope, event));
                });
                response.addResult(toResult(result, event));
            } catch (RuntimeException ex) {
                log.warn("best_effort 事件写入失败（已跳过）：event_type={} task_id={} error={}",
                        event.eventType(), event.taskId(), ex.getMessage());
                response.addResult(CallbackEventBatchResponse.EventResult.rejected(
                        event.eventId(), event.eventType(), safeError(ex)));
            }
        }
        log.info("批量事件写入完成（best_effort）：accepted={} duplicates={} rejected={}",
                response.getAccepted(), response.getDuplicates(), response.getRejected());
        return response;
    }

    // ---------------------------------------------------------------------
    // 校验（无 DB 访问；整批在进入事务前完成，避免事务内做无谓工作）
    // ---------------------------------------------------------------------

    private String resolveMode(CallbackEventBatchRequest request) {
        if (request == null) {
            throw invalid("请求体不能为空");
        }
        String mode = request.getMode();
        if (mode == null || mode.isBlank()) {
            return MODE_CRITICAL;
        }
        String normalized = mode.trim();
        if (!MODE_CRITICAL.equals(normalized) && !MODE_BEST_EFFORT.equals(normalized)) {
            throw invalid("mode 仅支持 critical / best_effort");
        }
        return normalized;
    }

    private List<ValidatedEvent> validate(CallbackEventBatchRequest request, String mode) {
        List<CallbackEventItem> items = request.getEvents();
        if (items == null || items.isEmpty()) {
            throw invalid("events 不能为空");
        }
        if (items.size() > MAX_BATCH_EVENTS) {
            throw invalid("单批事件数不能超过 " + MAX_BATCH_EVENTS + "（实际 " + items.size() + "）");
        }
        List<ValidatedEvent> validated = new ArrayList<>(items.size());
        Set<String> seenEventIds = new HashSet<>();
        int totalBytes = 0;
        for (int i = 0; i < items.size(); i++) {
            ValidatedEvent event = validateItem(items.get(i), i, mode);
            if (event.eventId() != null && !seenEventIds.add(event.eventId())) {
                throw invalid("批次内 event_id 重复：" + event.eventId());
            }
            totalBytes += event.payloadBytes();
            if (totalBytes > MAX_BATCH_PAYLOAD_BYTES) {
                throw invalid("整批 payload 不能超过 " + MAX_BATCH_PAYLOAD_BYTES + " 字节");
            }
            validated.add(event);
        }
        return validated;
    }

    private ValidatedEvent validateItem(CallbackEventItem item, int index, String mode) {
        if (item == null) {
            throw invalid("events[" + index + "] 不能为空");
        }
        String eventType = trimToNull(item.getEventType());
        if (eventType == null) {
            throw invalid("events[" + index + "].event_type 不能为空");
        }
        EventRegistry.EventSpec spec = EventRegistry.spec(eventType);
        if (spec == null) {
            throw invalid("未登记的事件类型：" + eventType + "（见 contracts/events/canonical-events.yaml）");
        }
        if (MODE_BEST_EFFORT.equals(mode) && spec.critical()) {
            throw invalid("best_effort 只允许非关键事件，包含关键事件：" + eventType);
        }
        if (item.getTaskId() == null) {
            throw invalid("events[" + index + "].task_id 不能为空（canonical 事件必须 task-scoped）");
        }
        int schemaVersion = item.getSchemaVersion() == null ? 1 : item.getSchemaVersion();
        if (schemaVersion != EventRegistry.SCHEMA_VERSION) {
            throw invalid("不支持的事件 schema 主版本：" + schemaVersion);
        }
        String actor = trimToNull(item.getActor());
        actor = actor == null ? "python" : actor;
        if (!ACTORS.contains(actor)) {
            throw invalid("actor 取值非法：" + actor);
        }
        String runId = trimToNull(item.getRunId());
        if (runId != null && runId.length() > RUN_ID_MAX_CHARS) {
            throw invalid("run_id 不能超过 " + RUN_ID_MAX_CHARS + " 字符");
        }
        String correlationId = trimToNull(item.getCorrelationId());
        if (correlationId != null && correlationId.length() > CORRELATION_ID_MAX_CHARS) {
            throw invalid("correlation_id 不能超过 " + CORRELATION_ID_MAX_CHARS + " 字符");
        }
        String eventId = trimToNull(item.getEventId());
        String semanticKey = trimToNull(item.getSemanticKey());
        if (eventId != null && !EVENT_ID_PATTERN.matcher(eventId).matches()) {
            throw invalid("event_id 格式非法（应为 evt-<32 位小写 hex>）：" + eventId);
        }
        if (eventId == null) {
            if (semanticKey == null) {
                throw invalid("event_id 与 semantic_key 至少提供一个");
            }
            if (semanticKey.length() > SEMANTIC_KEY_MAX_CHARS) {
                throw invalid("semantic_key 不能超过 " + SEMANTIC_KEY_MAX_CHARS + " 字符");
            }
        }
        Map<String, Object> payload = item.getPayload() == null ? Map.of() : item.getPayload();
        for (String key : spec.payloadRequired()) {
            if (payload.get(key) == null) {
                throw invalid("事件 " + eventType + " 缺少必填 payload 键：" + key);
            }
        }
        String payloadJson = serializePayload(payload);
        int payloadBytes = payloadJson.getBytes(StandardCharsets.UTF_8).length;
        if (payloadBytes > MAX_EVENT_PAYLOAD_BYTES) {
            throw invalid("事件 payload 超过 " + MAX_EVENT_PAYLOAD_BYTES + " 字节（实际 "
                    + payloadBytes + "）：" + eventType);
        }
        LocalDateTime occurredAt = item.getOccurredAt() == null
                ? null
                : LocalDateTime.ofInstant(item.getOccurredAt().toInstant(), ZoneId.systemDefault());
        return new ValidatedEvent(eventId, semanticKey, eventType, item.getTaskId(), runId,
                correlationId, actor, occurredAt, payloadJson, payloadBytes);
    }

    private String serializePayload(Map<String, Object> payload) {
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw invalid("事件 payload 序列化失败");
        }
    }

    // ---------------------------------------------------------------------
    // 内部
    // ---------------------------------------------------------------------

    private EventStore.TaskScope resolveScope(Long taskId, Map<Long, EventStore.TaskScope> cache) {
        EventStore.TaskScope cached = cache.get(taskId);
        if (cached != null) {
            return cached;
        }
        EventStore.TaskScope scope = eventStore.resolveTaskScope(taskId);
        if (scope == null) {
            throw invalid("事件归属任务不存在（task_id=" + taskId + "）");
        }
        cache.put(taskId, scope);
        return scope;
    }

    private EventStore.AppendCommand toCommand(EventStore.TaskScope scope, ValidatedEvent event) {
        return new EventStore.AppendCommand(scope, EventRegistry.Producer.PYTHON.code(),
                event.eventType(), event.payloadJson(), event.actor(), event.runId(),
                event.correlationId(), event.eventId(), event.semanticKey(), event.occurredAt());
    }

    private static CallbackEventBatchResponse.EventResult toResult(EventStore.AppendResult result,
                                                                    ValidatedEvent event) {
        return result.duplicate()
                ? CallbackEventBatchResponse.EventResult.duplicate(
                result.eventId(), event.eventType(), result.streamId(), result.streamSeq())
                : CallbackEventBatchResponse.EventResult.accepted(
                result.eventId(), event.eventType(), result.streamId(), result.streamSeq());
    }

    private static String safeError(RuntimeException ex) {
        if (ex instanceof BusinessException) {
            return ex.getMessage();
        }
        return "事件写入失败（" + ex.getClass().getSimpleName() + "）";
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, "事件上报校验失败：" + message);
    }

    /** 校验后的单条事件（payload 已序列化为 JSON 字符串并完成大小检查）。 */
    private record ValidatedEvent(String eventId, String semanticKey, String eventType, Long taskId,
                                  String runId, String correlationId, String actor,
                                  LocalDateTime occurredAt, String payloadJson, int payloadBytes) {
    }
}