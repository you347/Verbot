package com.verbot.autonomy.outbox.service;

import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.outbox.dto.AutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.AutonomyOutboxListData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxListData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkFailedRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkSentRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.entity.AgentOutbox;
import com.verbot.autonomy.outbox.mapper.AgentOutboxMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Autonomy 投递箱服务（K-J2 · AA-10）。
 *
 * <p><b>入队去重</b>：生产者提供 {@code dedupe_key}（64 位小写十六进制，UNIQUE）；
 * 重复入队返回已有行（{@code deduplicated=true}），不新建、不覆盖首写字段、不重复发事件。</p>
 *
 * <p><b>到期/过期</b>：内部查询只返回 {@code next_attempt_at <= now} 且
 * {@code expires_at} 为空或未过期的消息；过期消息不再投递。</p>
 *
 * <p><b>回写</b>：mark-sent 幂等（已 sent 重复回写 200 不重复发事件，已 dead 409
 * {@code AUTONOMY_OUTBOX_STATE_CONFLICT}）；mark-failed 自增 attempts，可重试且
 * {@code attempts < max-attempts} 置 failed + 指数退避并发射 {@code outbox_failed}，
 * 超过上限或 {@code retryable=false} 置 dead 并发射 {@code outbox_dead}。</p>
 *
 * <p><b>正文边界</b>：{@code body} 只留 {@code agent_outbox.body}，不写入事件；
 * 日志只含 id/枚举/计数，不打印 title/body/last_error。</p>
 *
 * <p><b>开关</b>：内部 4 个端点受 {@code verbot.autonomy.enabled} 控制，关闭时 503
 * {@code AUTONOMY_DISABLED}（契约明文）；用户历史查询不受影响。</p>
 */
@Service
public class AutonomyOutboxService {

    private static final Logger log = LoggerFactory.getLogger(AutonomyOutboxService.class);

    private static final int DEFAULT_LIST_LIMIT = 20;

    private static final int MAX_LIST_LIMIT = 100;

    private static final int MAX_TITLE_CHARS = 255;

    private static final int MAX_ERROR_CHARS = 512;

    private static final int MAX_CHANNEL_CHARS = 16;

    private static final int MAX_PRIORITY_CHARS = 8;

    /** 64 位小写十六进制（契约 {@code ^[0-9a-f]{64}$}）。 */
    private static final Pattern DEDUPE_KEY_PATTERN = Pattern.compile("^[0-9a-f]{64}$");

    private static final Set<String> CHANNELS = Set.of("daymind", "ws", "tauri", "inbox");

    private static final Set<String> PRIORITIES = Set.of("high", "normal", "low");

    private static final String DEFAULT_PRIORITY = "normal";

    /** 事件 payload 的短错误码（契约要求 error_code；请求无 code 字段）。 */
    private static final String ERROR_CODE_DELIVERY_FAILED = "delivery_failed";

    private final AgentOutboxMapper mapper;

    private final AgentEventStore agentEventStore;

    private final AutonomyProperties properties;

    private final ObjectMapper objectMapper;

    public AutonomyOutboxService(AgentOutboxMapper mapper, AgentEventStore agentEventStore,
                                 AutonomyProperties properties, ObjectMapper objectMapper) {
        this.mapper = mapper;
        this.agentEventStore = agentEventStore;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    // ==================================================================
    // 用户：历史查询
    // ==================================================================

    /** 当前用户主动消息历史（keyset：created_at DESC, id DESC；status 可选）。 */
    @Transactional(readOnly = true)
    public AutonomyOutboxListData list(long userId, String statusRaw, String limitRaw,
                                       String cursorRaw) {
        String status = parseOptionalStatus(statusRaw);
        int limit = parseLimit(limitRaw);
        LocalDateTime cursorCreatedAt = null;
        Long cursorId = null;
        if (cursorRaw != null && !cursorRaw.isBlank()) {
            cursorId = parsePositiveLong(cursorRaw.trim(), "cursor 非法");
            cursorCreatedAt = mapper.selectCursorCreatedAt(cursorId, userId);
            if (cursorCreatedAt == null) {
                throw AutonomyOutboxException.badRequest("cursor 非法");
            }
        }
        List<AgentOutbox> rows = new ArrayList<>(mapper.selectUserOutbox(userId, status,
                cursorCreatedAt, cursorId, limit + 1));
        boolean hasMore = rows.size() > limit;
        if (hasMore) {
            rows = new ArrayList<>(rows.subList(0, limit));
        }
        List<AutonomyOutboxItem> items = rows.stream().map(this::toView).toList();
        String nextCursor = hasMore && !rows.isEmpty()
                ? String.valueOf(rows.get(rows.size() - 1).getId()) : null;
        return new AutonomyOutboxListData(items, nextCursor);
    }

    // ==================================================================
    // 内部：入队 / 到期查询 / mark-sent / mark-failed
    // ==================================================================

    /** 内部入队（按 dedupe_key 幂等；首写同事务发 {@code outbox_queued}）。 */
    @Transactional
    public InternalAutonomyOutboxMessageData createMessage(
            InternalAutonomyOutboxMessageRequest request) {
        requireEnabled();
        if (request == null) {
            throw AutonomyOutboxException.badRequest("请求体不能为空");
        }
        long userId = request.getUserId() == null ? 0L : request.getUserId();
        if (userId < 1) {
            throw AutonomyOutboxException.badRequest("user_id 非法");
        }
        String channel = requireText(request.getChannel(), MAX_CHANNEL_CHARS, "channel")
                .toLowerCase(Locale.ROOT);
        if (!CHANNELS.contains(channel)) {
            throw AutonomyOutboxException.badRequest(
                    "channel 非法（daymind/ws/tauri/inbox）");
        }
        String priority = request.getPriority() == null || request.getPriority().isBlank()
                ? DEFAULT_PRIORITY : request.getPriority().trim().toLowerCase(Locale.ROOT);
        if (priority.length() > MAX_PRIORITY_CHARS || !PRIORITIES.contains(priority)) {
            throw AutonomyOutboxException.badRequest("priority 非法（high/normal/low）");
        }
        String title = requireText(request.getTitle(), MAX_TITLE_CHARS, "title");
        String dedupeKey = requireText(request.getDedupeKey(), 64, "dedupe_key");
        if (!DEDUPE_KEY_PATTERN.matcher(dedupeKey).matches()) {
            throw AutonomyOutboxException.badRequest("dedupe_key 非法（64 位小写十六进制）");
        }
        if (request.getRelatedTaskId() != null && request.getRelatedTaskId() < 1) {
            throw AutonomyOutboxException.badRequest("related_task_id 非法");
        }
        LocalDateTime now = LocalDateTime.now();
        LocalDateTime nextAttemptAt = request.getNextAttemptAt() == null
                ? now : request.getNextAttemptAt();

        AgentOutbox row = new AgentOutbox();
        row.setUserId(userId);
        row.setChannel(channel);
        row.setPriority(priority);
        row.setTitle(title);
        row.setBody(request.getBody());
        row.setDedupeKey(dedupeKey);
        row.setStatus(AutonomyOutboxStatus.PENDING.code());
        row.setNextAttemptAt(nextAttemptAt);
        row.setExpiresAt(request.getExpiresAt());
        row.setRelatedTaskId(request.getRelatedTaskId());
        row.setAttempts(0);
        row.setCreatedAt(now);
        row.setUpdatedAt(now);
        try {
            mapper.insert(row);
        } catch (RuntimeException e) {
            if (!isDuplicateKey(e)) {
                throw e;
            }
            // 并发首写：唯一键兜底，锁定读最新已提交行返回（不覆盖首写字段、不发事件）
            AgentOutbox existing = mapper.selectByDedupeKeyForUpdate(dedupeKey);
            if (existing == null) {
                throw e;
            }
            log.info("outbox 去重命中：outbox_id={} user_id={} channel={}",
                    existing.getId(), existing.getUserId(), existing.getChannel());
            return new InternalAutonomyOutboxMessageData(true, toInternal(existing));
        }
        AgentOutbox stored = mapper.selectById(row.getId());
        Map<String, Object> eventPayload = new LinkedHashMap<>();
        eventPayload.put("outbox_id", stored.getId());
        eventPayload.put("channel", stored.getChannel());
        eventPayload.put("status", stored.getStatus());
        appendEvent(stored, "outbox_queued",
                "outbox:" + stored.getId() + ":queued", eventPayload);
        log.info("outbox 入队：outbox_id={} user_id={} channel={} priority={}",
                stored.getId(), userId, channel, priority);
        return new InternalAutonomyOutboxMessageData(false, toInternal(stored));
    }

    /** 内部到期查询（status 缺省 pending；过期/未到期不返回；limit 1..100）。 */
    @Transactional(readOnly = true)
    public InternalAutonomyOutboxListData listInternal(String statusRaw, String limitRaw) {
        requireEnabled();
        AutonomyOutboxStatus status = statusRaw == null || statusRaw.isBlank()
                ? AutonomyOutboxStatus.PENDING : AutonomyOutboxStatus.parse(statusRaw);
        if (status == null) {
            throw AutonomyOutboxException.badRequest(
                    "status 非法（pending/sent/failed/dead）");
        }
        int limit = parseLimit(limitRaw);
        List<InternalAutonomyOutboxItem> messages = mapper
                .selectDue(status.code(), LocalDateTime.now(), limit)
                .stream().map(this::toInternal).toList();
        return new InternalAutonomyOutboxListData(messages);
    }

    /**
     * 回写投递成功（幂等）：已 sent 重复回写 200（不重复发事件）；已 dead 409。
     * 同事务发射 {@code outbox_sent}。
     */
    @Transactional
    public InternalAutonomyOutboxItem markSent(String idRaw,
                                               InternalAutonomyOutboxMarkSentRequest request) {
        requireEnabled();
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        LocalDateTime now = LocalDateTime.now();
        LocalDateTime sentAt = request == null || request.getSentAt() == null
                ? now : request.getSentAt();

        AgentOutbox current = mapper.selectByIdForUpdate(id);
        if (current == null) {
            throw AutonomyOutboxException.notFound();
        }
        AutonomyOutboxStatus status = AutonomyOutboxStatus.parse(current.getStatus());
        if (status == null) {
            throw AutonomyOutboxException.conflict("AUTONOMY_OUTBOX_STATE_CONFLICT",
                    "投递状态非法（" + current.getStatus() + "）");
        }
        if (status == AutonomyOutboxStatus.SENT) {
            return toInternal(current);
        }
        if (status == AutonomyOutboxStatus.DEAD) {
            throw AutonomyOutboxException.conflict("AUTONOMY_OUTBOX_STATE_CONFLICT",
                    "死信不可回写为已发送");
        }
        int rows = mapper.markSent(id, sentAt);
        if (rows == 0) {
            throw AutonomyOutboxException.conflict("AUTONOMY_OUTBOX_STATE_CONFLICT",
                    "投递状态已变化，请刷新后重试");
        }
        AgentOutbox updated = mapper.selectById(id);
        Map<String, Object> eventPayload = new LinkedHashMap<>();
        eventPayload.put("outbox_id", id);
        eventPayload.put("channel", updated.getChannel());
        eventPayload.put("status", updated.getStatus());
        appendEvent(updated, "outbox_sent",
                "outbox:" + id + ":sent", eventPayload);
        log.info("outbox 已发送：outbox_id={} channel={} status=sent", id, updated.getChannel());
        return toInternal(updated);
    }

    /**
     * 回写投递失败（重试/退避/死信）。
     *
     * <p>{@code attempts+1}；可重试且未达上限 → failed + 指数退避 + {@code outbox_failed}；
     * 超过上限或 {@code retryable=false} → dead + {@code outbox_dead}。
     * 已 sent/dead 的冲突回写 409 {@code AUTONOMY_OUTBOX_STATE_CONFLICT}。</p>
     */
    @Transactional
    public InternalAutonomyOutboxItem markFailed(String idRaw,
                                                 InternalAutonomyOutboxMarkFailedRequest request) {
        requireEnabled();
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        if (request == null) {
            throw AutonomyOutboxException.badRequest("请求体不能为空");
        }
        String errorMessage = requireText(request.getErrorMessage(), MAX_ERROR_CHARS,
                "error_message");
        boolean retryable = request.getRetryable() == null || request.getRetryable();
        Integer retryAfterSeconds = request.getRetryAfterSeconds();
        if (retryAfterSeconds != null && (retryAfterSeconds < 0 || retryAfterSeconds > 86400)) {
            throw AutonomyOutboxException.badRequest("retry_after_seconds 非法（0..86400）");
        }

        LocalDateTime now = LocalDateTime.now();
        AgentOutbox current = mapper.selectByIdForUpdate(id);
        if (current == null) {
            throw AutonomyOutboxException.notFound();
        }
        AutonomyOutboxStatus status = AutonomyOutboxStatus.parse(current.getStatus());
        if (status == null || status.isTerminal()) {
            throw AutonomyOutboxException.conflict("AUTONOMY_OUTBOX_STATE_CONFLICT",
                    "已 sent/dead 的消息不可回写失败");
        }
        int attempts = (current.getAttempts() == null ? 0 : current.getAttempts()) + 1;
        // 渠道可单独覆盖上限（如 daymind 5 次 / ws 2 次）；未配置回退全局 max-attempts
        int maxAttempts = properties.getOutbox().maxAttemptsFor(current.getChannel());
        boolean dead = !retryable || attempts >= maxAttempts;
        String nextStatus = dead
                ? AutonomyOutboxStatus.DEAD.code() : AutonomyOutboxStatus.FAILED.code();
        LocalDateTime nextAttemptAt = dead ? null
                : now.plusSeconds(backoffSeconds(attempts, retryAfterSeconds));
        String lastError = sanitizeLastError(errorMessage, current.getBody());

        int rows = mapper.markFailed(id, current.getAttempts() == null ? 0 : current.getAttempts(),
                nextStatus, attempts, nextAttemptAt, lastError);
        if (rows == 0) {
            throw AutonomyOutboxException.conflict("AUTONOMY_OUTBOX_STATE_CONFLICT",
                    "投递状态已变化，请刷新后重试");
        }
        AgentOutbox updated = mapper.selectById(id);
        Map<String, Object> eventPayload = new LinkedHashMap<>();
        eventPayload.put("outbox_id", id);
        eventPayload.put("attempts", attempts);
        eventPayload.put("error_code", ERROR_CODE_DELIVERY_FAILED);
        if (dead) {
            appendEvent(updated, "outbox_dead",
                    "outbox:" + id + ":dead", eventPayload);
        } else {
            appendEvent(updated, "outbox_failed",
                    "outbox:" + id + ":failed:" + attempts, eventPayload);
        }
        log.info("outbox 投递失败：outbox_id={} attempts={} status={}",
                id, attempts, nextStatus);
        return toInternal(updated);
    }

    // ==================================================================
    // 视图 / 校验 / 事件
    // ==================================================================

    private void requireEnabled() {
        if (!properties.isEnabled()) {
            throw AutonomyOutboxException.disabled();
        }
    }

    private String parseOptionalStatus(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        AutonomyOutboxStatus status = AutonomyOutboxStatus.parse(raw);
        if (status == null) {
            throw AutonomyOutboxException.badRequest(
                    "status 非法（pending/sent/failed/dead）");
        }
        return status.code();
    }

    private int parseLimit(String raw) {
        if (raw == null || raw.isBlank()) {
            return DEFAULT_LIST_LIMIT;
        }
        int limit;
        try {
            limit = Integer.parseInt(raw.trim());
        } catch (NumberFormatException e) {
            throw AutonomyOutboxException.badRequest("limit 非法（1..100）");
        }
        if (limit < 1 || limit > MAX_LIST_LIMIT) {
            throw AutonomyOutboxException.badRequest("limit 非法（1..100）");
        }
        return limit;
    }

    private String requireText(String raw, int maxChars, String field) {
        if (raw == null || raw.isBlank()) {
            throw AutonomyOutboxException.badRequest(field + " 不能为空");
        }
        String value = raw.trim();
        if (value.length() > maxChars) {
            throw AutonomyOutboxException.badRequest(
                    field + " 长度不能超过 " + maxChars + " 个字符");
        }
        return value;
    }

    private static long parsePositiveLong(String raw, String message) {
        if (raw == null || raw.isBlank()) {
            throw AutonomyOutboxException.badRequest(message);
        }
        try {
            long value = Long.parseLong(raw);
            if (value < 1) {
                throw AutonomyOutboxException.badRequest(message);
            }
            return value;
        } catch (NumberFormatException e) {
            throw AutonomyOutboxException.badRequest(message);
        }
    }

    /** 指数退避：base * 2^(attempts-1)，封顶 retry-max-seconds；请求提示优先。 */
    private long backoffSeconds(int attempts, Integer retryAfterSeconds) {
        if (retryAfterSeconds != null) {
            return retryAfterSeconds;
        }
        long base = Math.max(1L, properties.getOutbox().getRetryBaseSeconds());
        long cap = Math.max(base, properties.getOutbox().getRetryMaxSeconds());
        int shift = Math.min(Math.max(attempts - 1, 0), 20);
        long delay = base << shift;
        if (delay <= 0) {
            // 移位溢出兜底：直接封顶
            return cap;
        }
        return Math.min(delay, cap);
    }

    /**
     * 脱敏摘要：若正文出现在错误信息中则替换为 {@code [body]}，再截断到 512。
     * 调用方仍应传入已脱敏摘要（契约）；此处为正文防泄漏兜底。
     */
    private static String sanitizeLastError(String errorMessage, String body) {
        String value = errorMessage.trim();
        if (body != null && !body.isBlank() && value.contains(body)) {
            value = value.replace(body, "[body]");
        }
        if (value.length() > MAX_ERROR_CHARS) {
            value = value.substring(0, MAX_ERROR_CHARS);
        }
        return value;
    }

    private AutonomyOutboxItem toView(AgentOutbox row) {
        return new AutonomyOutboxItem(
                row.getId(),
                row.getChannel(),
                row.getPriority(),
                row.getTitle(),
                row.getBody(),
                row.getStatus(),
                row.getNextAttemptAt(),
                row.getRelatedTaskId(),
                row.getExpiresAt(),
                row.getAttempts(),
                row.getLastError(),
                row.getSentAt(),
                row.getCreatedAt(),
                row.getUpdatedAt());
    }

    private InternalAutonomyOutboxItem toInternal(AgentOutbox row) {
        return new InternalAutonomyOutboxItem(
                row.getId(),
                row.getUserId(),
                row.getChannel(),
                row.getPriority(),
                row.getTitle(),
                row.getBody(),
                row.getDedupeKey(),
                row.getStatus(),
                row.getNextAttemptAt(),
                row.getExpiresAt(),
                row.getRelatedTaskId(),
                row.getAttempts(),
                row.getLastError(),
                row.getSentAt(),
                row.getCreatedAt(),
                row.getUpdatedAt());
    }

    /**
     * 同事务写 outbox 审计事件（payload 只含 id/枚举/计数/短码）。
     *
     * <p>落 {@code agent_events}（K-EVENT）：user_id/outbox_id 直接落列，不再写
     * {@code task_events} 哨兵 {@code task_id=0}；正文仍只留 {@code agent_outbox.body}。</p>
     */
    private void appendEvent(AgentOutbox row, String eventType, String semanticKey,
                             Map<String, Object> payload) {
        String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new IllegalStateException("outbox 事件 payload 序列化失败", e);
        }
        agentEventStore.append(row.getUserId(), eventType, payloadJson, semanticKey,
                null, null, row.getId());
    }

    /**
     * 判断异常是否为唯一键冲突（兼容 Spring 翻译后的 DuplicateKeyException 与驱动原始异常）。
     */
    private static boolean isDuplicateKey(Throwable error) {
        Throwable current = error;
        while (current != null) {
            if (current instanceof DuplicateKeyException) {
                return true;
            }
            if (current instanceof java.sql.SQLIntegrityConstraintViolationException) {
                return true;
            }
            String message = current.getMessage();
            if (message != null && message.contains("Duplicate entry")) {
                return true;
            }
            current = current.getCause();
        }
        return false;
    }
}