package com.verbot.autonomy.inbox.service;

import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.AutonomyInboxDecisionRequest;
import com.verbot.autonomy.inbox.dto.AutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.AutonomyInboxListData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxAckRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxClaimRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxListData;
import com.verbot.autonomy.inbox.entity.AgentInbox;
import com.verbot.autonomy.inbox.mapper.AgentInboxMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Autonomy 收件箱服务（K-J2 · AA-08）。
 *
 * <p><b>写入去重</b>：{@code dedupe_key = sha256(event_type|source|source_id|user_id)}，
 * UNIQUE 兜底；重复写入返回已有行（{@code deduplicated=true}），不覆盖首写字段。</p>
 *
 * <p><b>提案唯一</b>：同一 goal 的 pending {@code event_type='proposal'} 至多 1 条。
 * K-C 未建部分唯一索引；本服务在事务内先锁用户行再计数，冲突返回 409
 * {@code AUTONOMY_INBOX_PROPOSAL_PENDING}（服务层保护，契约未列该 reason_code）。</p>
 *
 * <p><b>租约</b>：claim 为单条条件 UPDATE（单赢家），租约默认 60s；过期可被重新领取，
 * 旧持有者 ack 409 {@code AUTONOMY_INBOX_LEASE_LOST}。</p>
 *
 * <p><b>决策</b>：仅 {@code event_type=proposal}；approve→done、reject→dropped、
 * defer 保持 pending 并把 {@code available_at} 推迟 1 小时。决策标记写入
 * {@code payload_json.decision}（K-C 表结构无 decision 列），重复相同决策幂等、
 * 不同决策 409。事件与业务写入同事务（fail-closed）。</p>
 *
 * <p><b>开关</b>：内部 4 个端点受 {@code verbot.autonomy.enabled} 控制，关闭时 503
 * {@code AUTONOMY_DISABLED}（契约明文）；用户列表/决策不受影响。</p>
 */
@Service
public class AutonomyInboxService {

    private static final Logger log = LoggerFactory.getLogger(AutonomyInboxService.class);

    private static final int DEFAULT_LIST_LIMIT = 20;

    private static final int MAX_LIST_LIMIT = 100;

    private static final int MAX_EVENT_TYPE_CHARS = 64;

    private static final int MAX_SOURCE_CHARS = 64;

    private static final int MAX_SOURCE_ID_CHARS = 128;

    private static final int MAX_CLAIMED_BY_CHARS = 64;

    private static final int MAX_ERROR_CHARS = 512;

    private static final int MAX_REASON_CHARS = 512;

    /** defer 推迟窗口：契约未定义具体时长，固定 1 小时后重新到期（见报告未决）。 */
    private static final Duration DEFER_DELAY = Duration.ofHours(1);

    private static final String PROPOSAL_EVENT_TYPE = "proposal";

    private static final Set<String> ACK_OUTCOMES = Set.of("done", "dropped", "failed");

    private final AgentInboxMapper mapper;

    private final AgentEventStore agentEventStore;

    private final AutonomyProperties properties;

    private final ObjectMapper objectMapper;

    public AutonomyInboxService(AgentInboxMapper mapper, AgentEventStore agentEventStore,
                               AutonomyProperties properties, ObjectMapper objectMapper) {
        this.mapper = mapper;
        this.agentEventStore = agentEventStore;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    // ==================================================================
    // 用户：列表 / 决策
    // ==================================================================

    /** 当前用户收件箱（keyset：created_at DESC, id DESC；status/event_type 可选）。 */
    @Transactional(readOnly = true)
    public AutonomyInboxListData list(long userId, String statusRaw, String eventTypeRaw,
                                      String limitRaw, String cursorRaw) {
        String status = parseOptionalStatus(statusRaw);
        String eventType = parseOptionalEventType(eventTypeRaw);
        int limit = parseLimit(limitRaw);
        LocalDateTime cursorCreatedAt = null;
        Long cursorId = null;
        if (cursorRaw != null && !cursorRaw.isBlank()) {
            cursorId = parsePositiveLong(cursorRaw.trim(), "cursor 非法");
            cursorCreatedAt = mapper.selectCursorCreatedAt(cursorId, userId);
            if (cursorCreatedAt == null) {
                throw AutonomyInboxException.badRequest("cursor 非法");
            }
        }
        List<AgentInbox> rows = new ArrayList<>(mapper.selectUserInbox(userId, status, eventType,
                cursorCreatedAt, cursorId, limit + 1));
        boolean hasMore = rows.size() > limit;
        if (hasMore) {
            rows = new ArrayList<>(rows.subList(0, limit));
        }
        List<AutonomyInboxItem> items = rows.stream().map(this::toView).toList();
        String nextCursor = hasMore && !rows.isEmpty()
                ? String.valueOf(rows.get(rows.size() - 1).getId()) : null;
        return new AutonomyInboxListData(items, nextCursor);
    }

    /**
     * 提案决策（approve/reject/defer）。
     *
     * <p>仅 {@code event_type=proposal}；同一 decision 幂等（200、无事件），不同 decision
     * 409。approve→done、reject→dropped、defer 保持 pending 并推迟 available_at；
     * 同事务发射 {@code inbox_decided}。</p>
     */
    @Transactional
    public AutonomyInboxItem decide(long userId, String idRaw,
                                    AutonomyInboxDecisionRequest request) {
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        if (request == null || request.getDecision() == null || request.getDecision().isBlank()) {
            throw AutonomyInboxException.badRequest("decision 不能为空（approve/reject/defer）");
        }
        AutonomyDecision decision = AutonomyDecision.parse(request.getDecision());
        if (decision == null) {
            throw AutonomyInboxException.badRequest("decision 非法（approve/reject/defer）");
        }
        String reason = trimToNull(request.getReason());
        if (reason != null && reason.length() > MAX_REASON_CHARS) {
            throw AutonomyInboxException.badRequest("reason 长度不能超过 512 个字符");
        }

        AgentInbox current = mapper.selectOwnedForUpdate(id, userId);
        if (current == null) {
            throw AutonomyInboxException.notFound();
        }
        if (!PROPOSAL_EVENT_TYPE.equals(current.getEventType())) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_DECIDABLE",
                    "仅 proposal 事件可决策");
        }
        AutonomyInboxStatus status = AutonomyInboxStatus.parse(current.getStatus());
        if (status == null) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_DECIDABLE",
                    "收件箱状态非法（" + current.getStatus() + "）");
        }
        Map<String, Object> payload = parsePayload(current.getPayloadJson());
        String priorDecision = payload == null ? null : stringValue(payload.get("decision"));

        if (status.isTerminal()) {
            if (priorDecision == null) {
                throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_DECIDABLE",
                        "提案已由内部处理进入终态，不可决策");
            }
            if (priorDecision.equals(decision.code())) {
                return toView(current);
            }
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_ALREADY_DECIDED",
                    "提案已有不同决策（" + priorDecision + "）");
        }
        if (status != AutonomyInboxStatus.PENDING) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_DECIDABLE",
                    "仅 pending 提案可决策（当前 " + status.code() + "）");
        }
        if (priorDecision != null) {
            if (priorDecision.equals(decision.code())) {
                return toView(current);
            }
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_ALREADY_DECIDED",
                    "提案已有不同决策（" + priorDecision + "）");
        }

        LocalDateTime now = LocalDateTime.now();
        if (isProposalExpired(payload, now)) {
            // LA-14：提案审批超时按拒绝处理（dropped），随后以 409 告知调用方
            expireProposal(current, userId, payload, now);
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_EXPIRED",
                    "提案审批已超时，按拒绝处理");
        }
        String newStatus;
        LocalDateTime availableAt = current.getAvailableAt();
        LocalDateTime processedAt;
        switch (decision) {
            case APPROVE -> {
                newStatus = AutonomyInboxStatus.DONE.code();
                processedAt = now;
            }
            case REJECT -> {
                newStatus = AutonomyInboxStatus.DROPPED.code();
                processedAt = now;
            }
            case DEFER -> {
                newStatus = AutonomyInboxStatus.PENDING.code();
                processedAt = null;
                availableAt = now.plus(DEFER_DELAY);
            }
            default -> throw AutonomyInboxException.badRequest("decision 非法");
        }
        Map<String, Object> merged = payload == null
                ? new LinkedHashMap<>() : new LinkedHashMap<>(payload);
        merged.put("decision", decision.code());
        if (reason != null) {
            merged.put("decision_reason", reason);
        }
        int rows = mapper.applyDecision(id, userId, status.code(), newStatus, availableAt,
                writeJson(merged), processedAt);
        if (rows == 0) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_DECIDABLE",
                    "提案状态已变化，请刷新后重试");
        }
        AgentInbox updated = mapper.selectOwnedForUpdate(id, userId);
        Map<String, Object> eventPayload = new LinkedHashMap<>();
        eventPayload.put("inbox_id", id);
        eventPayload.put("event_type", updated.getEventType());
        eventPayload.put("decision", decision.code());
        appendEvent(updated, "inbox_decided",
                "inbox:" + id + ":decided:" + decision.code(), eventPayload);
        log.info("inbox 决策：inbox_id={} user_id={} decision={} status={}",
                id, userId, decision.code(), newStatus);
        return toView(updated);
    }

    /**
     * LA-14：把已超时的 pending 提案按拒绝处理（dropped + decision=reject + reason=approval_timeout）。
     *
     * @return 本次实际关闭的提案数
     */
    @Transactional
    public int expireTimedOutProposals(LocalDateTime now) {
        LocalDateTime currentTime = now == null ? LocalDateTime.now() : now;
        List<AgentInbox> pending = mapper.selectPendingProposals(MAX_LIST_LIMIT);
        int expired = 0;
        for (AgentInbox row : pending) {
            Map<String, Object> payload = parsePayload(row.getPayloadJson());
            if (!isProposalExpired(payload, currentTime)) {
                continue;
            }
            if (expireProposal(row, row.getUserId(), payload, currentTime)) {
                expired++;
            }
        }
        return expired;
    }

    private static boolean isProposalExpired(Map<String, Object> payload, LocalDateTime now) {
        if (payload == null || !payload.containsKey("expires_at")) {
            return false;
        }
        LocalDateTime expiresAt = parseExpiresAt(payload.get("expires_at"));
        return expiresAt != null && !expiresAt.isAfter(now);
    }

    private static LocalDateTime parseExpiresAt(Object raw) {
        if (raw instanceof LocalDateTime value) {
            return value;
        }
        if (raw instanceof Number number) {
            return LocalDateTime.ofInstant(Instant.ofEpochMilli(number.longValue()),
                    ZoneId.systemDefault());
        }
        if (!(raw instanceof String text) || text.isBlank()) {
            return null;
        }
        String value = text.trim();
        try {
            return LocalDateTime.parse(value);
        } catch (DateTimeParseException ignored) {
            // 继续尝试带时区格式
        }
        try {
            return OffsetDateTime.parse(value)
                    .atZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime();
        } catch (DateTimeParseException ignored) {
            // 继续尝试 instant
        }
        try {
            return LocalDateTime.ofInstant(Instant.parse(value), ZoneId.systemDefault());
        } catch (DateTimeParseException e) {
            return null;
        }
    }

    private boolean expireProposal(AgentInbox row, long userId, Map<String, Object> payload,
                                   LocalDateTime now) {
        Map<String, Object> merged = payload == null
                ? new LinkedHashMap<>() : new LinkedHashMap<>(payload);
        merged.put("decision", "reject");
        merged.put("decision_reason", "approval_timeout");
        int rows = mapper.applyDecision(row.getId(), userId, AutonomyInboxStatus.PENDING.code(),
                AutonomyInboxStatus.DROPPED.code(), row.getAvailableAt(), writeJson(merged), now);
        if (rows == 0) {
            return false;
        }
        Map<String, Object> eventPayload = new LinkedHashMap<>();
        eventPayload.put("inbox_id", row.getId());
        eventPayload.put("event_type", row.getEventType());
        eventPayload.put("decision", "reject");
        eventPayload.put("reason_code", "approval_timeout");
        appendEvent(row, "inbox_decided",
                "inbox:" + row.getId() + ":decided:reject", eventPayload);
        log.info("提案审批超时按拒绝处理：inbox_id={} user_id={}", row.getId(), userId);
        return true;
    }

    // ==================================================================
    // 内部：写入 / 查询 / claim / ack
    // ==================================================================

    /** 内部写入事件（按 dedupe_key 幂等；首写 inbox_received，重复 inbox_deduplicated）。 */
    @Transactional
    public InternalAutonomyInboxEventData createEvent(
            InternalAutonomyInboxEventRequest request) {
        requireEnabled();
        if (request == null) {
            throw AutonomyInboxException.badRequest("请求体不能为空");
        }
        long userId = request.getUserId() == null ? 0L : request.getUserId();
        if (userId < 1) {
            throw AutonomyInboxException.badRequest("user_id 非法");
        }
        if (request.getGoalId() != null && request.getGoalId() < 1) {
            throw AutonomyInboxException.badRequest("goal_id 非法");
        }
        String eventType = requireText(request.getEventType(), MAX_EVENT_TYPE_CHARS, "event_type");
        String source = requireText(request.getSource(), MAX_SOURCE_CHARS, "source");
        String sourceId = request.getSourceId() == null ? "" : request.getSourceId().trim();
        if (sourceId.length() > MAX_SOURCE_ID_CHARS) {
            throw AutonomyInboxException.badRequest("source_id 长度不能超过 128 个字符");
        }
        String dedupeKey = dedupeKey(eventType, source, sourceId, userId);
        LocalDateTime now = LocalDateTime.now();
        LocalDateTime availableAt = request.getAvailableAt() == null
                ? now : request.getAvailableAt();
        String payloadJson = serializePayload(request.getPayloadJson());

        boolean proposal = PROPOSAL_EVENT_TYPE.equals(eventType);
        if (proposal && request.getGoalId() != null) {
            // 提案唯一性：锁用户行串行化同用户并发 proposal 写入；先判同键重放，再判 pending 冲突
            mapper.lockUser(userId);
            AgentInbox existing = mapper.selectByDedupeKeyForUpdate(dedupeKey);
            if (existing != null) {
                return deduplicated(existing);
            }
            if (mapper.countPendingProposals(userId, request.getGoalId()) > 0) {
                throw AutonomyInboxException.conflict("AUTONOMY_INBOX_PROPOSAL_PENDING",
                        "该目标已有待审核提案，请先决策后再提交新提案");
            }
        }

        AgentInbox row = new AgentInbox();
        row.setUserId(userId);
        row.setGoalId(request.getGoalId());
        row.setEventType(eventType);
        row.setSource(source);
        row.setSourceId(sourceId);
        row.setPayloadJson(payloadJson);
        row.setDedupeKey(dedupeKey);
        row.setStatus(AutonomyInboxStatus.PENDING.code());
        row.setAvailableAt(availableAt);
        row.setAttempts(0);
        row.setCreatedAt(now);
        row.setUpdatedAt(now);
        try {
            mapper.insert(row);
        } catch (RuntimeException e) {
            if (!isDuplicateKey(e)) {
                throw e;
            }
            // 并发首写：唯一键兜底，锁定读最新已提交行返回（不覆盖首写字段）
            AgentInbox existing = mapper.selectByDedupeKeyForUpdate(dedupeKey);
            if (existing == null) {
                throw e;
            }
            return deduplicated(existing);
        }
        AgentInbox stored = mapper.selectById(row.getId());
        Map<String, Object> eventPayload = new LinkedHashMap<>();
        eventPayload.put("inbox_id", stored.getId());
        eventPayload.put("event_type", stored.getEventType());
        eventPayload.put("source", stored.getSource());
        appendEvent(stored, "inbox_received",
                "inbox:" + stored.getId() + ":received", eventPayload);
        log.info("inbox 写入：inbox_id={} user_id={} event_type={} source={}",
                stored.getId(), userId, eventType, source);
        return new InternalAutonomyInboxEventData(false, toInternal(stored));
    }

    /** 内部到期查询（status 缺省 pending；limit 受 claim-limit 钳制）。 */
    @Transactional(readOnly = true)
    public InternalAutonomyInboxListData listInternal(String statusRaw, String availableBeforeRaw,
                                                      String limitRaw) {
        requireEnabled();
        AutonomyInboxStatus status = statusRaw == null || statusRaw.isBlank()
                ? AutonomyInboxStatus.PENDING : AutonomyInboxStatus.parse(statusRaw);
        if (status == null) {
            throw AutonomyInboxException.badRequest(
                    "status 非法（pending/processing/done/dropped/failed）");
        }
        LocalDateTime availableBefore = parseAvailableBefore(availableBeforeRaw);
        int limit = parseLimit(limitRaw);
        int claimLimit = properties.getInbox().getClaimLimit();
        if (claimLimit > 0) {
            limit = Math.min(limit, claimLimit);
        }
        List<InternalAutonomyInboxItem> events = mapper
                .selectAvailable(status.code(), availableBefore, limit)
                .stream().map(this::toInternal).toList();
        return new InternalAutonomyInboxListData(events, null);
    }

    /**
     * 领取（单赢家）：仅 pending/processing、available_at 到期且租约未生效的行；
     * 成功写租约（默认 60s）、attempts+1、状态置 processing。
     */
    @Transactional
    public InternalAutonomyInboxItem claim(String idRaw, InternalAutonomyInboxClaimRequest request) {
        requireEnabled();
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        if (request == null) {
            throw AutonomyInboxException.badRequest("请求体不能为空");
        }
        String claimedBy = requireText(request.getClaimedBy(), MAX_CLAIMED_BY_CHARS, "claimed_by");
        int leaseSeconds;
        if (request.getLeaseSeconds() == null) {
            leaseSeconds = properties.getInbox().getLeaseSeconds();
        } else {
            leaseSeconds = request.getLeaseSeconds();
        }
        if (leaseSeconds < 1 || leaseSeconds > 600) {
            throw AutonomyInboxException.badRequest("lease_seconds 非法（1..600）");
        }

        LocalDateTime now = LocalDateTime.now();
        int rows = mapper.claim(id, claimedBy, now.plusSeconds(leaseSeconds), now);
        if (rows == 1) {
            AgentInbox claimed = mapper.selectById(id);
            log.info("inbox claim：inbox_id={} claimed_by={} lease={}s",
                    id, claimedBy, leaseSeconds);
            return toInternal(claimed);
        }
        AgentInbox current = mapper.selectByIdForUpdate(id);
        if (current == null) {
            throw AutonomyInboxException.notFound();
        }
        AutonomyInboxStatus status = AutonomyInboxStatus.parse(current.getStatus());
        if (status == null || status.isTerminal()) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_CLAIMABLE",
                    "事件已进入终态，不可领取");
        }
        if (current.getLeaseUntil() != null && current.getLeaseUntil().isAfter(now)) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_LEASE_HELD",
                    "事件租约被占用，稍后重试");
        }
        throw AutonomyInboxException.conflict("AUTONOMY_INBOX_NOT_CLAIMABLE",
                "事件尚未到可领取时间");
    }

    /**
     * 回写处理结果（done/dropped/failed）。
     *
     * <p>终态幂等：重复相同 outcome 200（无事件），不同 outcome 409 ACK_CONFLICT；
     * 活动态只有当前租约持有者（claimed_by 匹配且未过期）可 ack，否则 409 LEASE_LOST。
     * dropped 同事务发射 {@code inbox_dropped}。</p>
     */
    @Transactional
    public InternalAutonomyInboxItem ack(String idRaw, InternalAutonomyInboxAckRequest request) {
        requireEnabled();
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        if (request == null) {
            throw AutonomyInboxException.badRequest("请求体不能为空");
        }
        String claimedBy = requireText(request.getClaimedBy(), MAX_CLAIMED_BY_CHARS, "claimed_by");
        String outcome = request.getOutcome() == null
                ? "" : request.getOutcome().trim().toLowerCase(Locale.ROOT);
        if (!ACK_OUTCOMES.contains(outcome)) {
            throw AutonomyInboxException.badRequest("outcome 非法（done/dropped/failed）");
        }
        String lastError = trimToNull(request.getLastError());
        if (lastError != null && lastError.length() > MAX_ERROR_CHARS) {
            throw AutonomyInboxException.badRequest("last_error 长度不能超过 512 个字符");
        }

        LocalDateTime now = LocalDateTime.now();
        AgentInbox current = mapper.selectByIdForUpdate(id);
        if (current == null) {
            throw AutonomyInboxException.notFound();
        }
        AutonomyInboxStatus status = AutonomyInboxStatus.parse(current.getStatus());
        if (status == null) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_ACK_CONFLICT",
                    "收件箱状态非法（" + current.getStatus() + "）");
        }
        if (status.isTerminal()) {
            if (status.code().equals(outcome)) {
                return toInternal(current);
            }
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_ACK_CONFLICT",
                    "事件已进入终态 " + status.code() + "，不能回写 " + outcome);
        }
        if (current.getClaimedBy() == null || !current.getClaimedBy().equals(claimedBy)
                || current.getLeaseUntil() == null || !current.getLeaseUntil().isAfter(now)) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_LEASE_LOST",
                    "租约已丢失或已过期，不能回写");
        }
        int rows = mapper.finish(id, outcome, now, "failed".equals(outcome) ? lastError : null);
        if (rows == 0) {
            throw AutonomyInboxException.conflict("AUTONOMY_INBOX_LEASE_LOST",
                    "租约已丢失或已过期，不能回写");
        }
        AgentInbox updated = mapper.selectById(id);
        if ("dropped".equals(outcome)) {
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("inbox_id", id);
            payload.put("event_type", updated.getEventType());
            payload.put("reason_code", "acked_dropped");
            appendEvent(updated, "inbox_dropped",
                    "inbox:" + id + ":dropped", payload);
        }
        log.info("inbox ack：inbox_id={} claimed_by={} outcome={}", id, claimedBy, outcome);
        return toInternal(updated);
    }

    // ==================================================================
    // 去重 / 视图 / 事件
    // ==================================================================

    /** 去重键：{@code sha256(event_type|source|source_id|user_id)} 小写十六进制。 */
    public static String dedupeKey(String eventType, String source, String sourceId, long userId) {
        String input = eventType + "|" + source + "|" + sourceId + "|" + userId;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(
                    digest.digest(input.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    private InternalAutonomyInboxEventData deduplicated(AgentInbox existing) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("inbox_id", existing.getId());
        payload.put("event_type", existing.getEventType());
        appendEvent(existing, "inbox_deduplicated",
                "inbox:" + existing.getId() + ":deduplicated", payload);
        log.info("inbox 去重命中：inbox_id={} event_type={} dedupe_key={}",
                existing.getId(), existing.getEventType(), existing.getDedupeKey());
        return new InternalAutonomyInboxEventData(true, toInternal(existing));
    }

    private void requireEnabled() {
        if (!properties.isEnabled()) {
            throw AutonomyInboxException.disabled();
        }
    }

    private String parseOptionalStatus(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        AutonomyInboxStatus status = AutonomyInboxStatus.parse(raw);
        if (status == null) {
            throw AutonomyInboxException.badRequest(
                    "status 非法（pending/processing/done/dropped/failed）");
        }
        return status.code();
    }

    private String parseOptionalEventType(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String value = raw.trim();
        if (value.length() > MAX_EVENT_TYPE_CHARS) {
            throw AutonomyInboxException.badRequest("event_type 长度不能超过 64 个字符");
        }
        return value;
    }

    private int parseLimit(String raw) {
        if (raw == null || raw.isBlank()) {
            return DEFAULT_LIST_LIMIT;
        }
        int limit;
        try {
            limit = Integer.parseInt(raw.trim());
        } catch (NumberFormatException e) {
            throw AutonomyInboxException.badRequest("limit 非法（1..100）");
        }
        if (limit < 1 || limit > MAX_LIST_LIMIT) {
            throw AutonomyInboxException.badRequest("limit 非法（1..100）");
        }
        return limit;
    }

    private LocalDateTime parseAvailableBefore(String raw) {
        if (raw == null || raw.isBlank()) {
            return LocalDateTime.now();
        }
        String value = raw.trim();
        try {
            return LocalDateTime.parse(value);
        } catch (DateTimeParseException ignored) {
            // 继续尝试带时区格式
        }
        try {
            return OffsetDateTime.parse(value).toLocalDateTime();
        } catch (DateTimeParseException ignored) {
            // 继续尝试 instant
        }
        try {
            return Instant.parse(value).atZone(ZoneId.systemDefault()).toLocalDateTime();
        } catch (DateTimeParseException e) {
            throw AutonomyInboxException.badRequest("available_before 非法（ISO 8601）");
        }
    }

    private String requireText(String raw, int maxChars, String field) {
        if (raw == null || raw.isBlank()) {
            throw AutonomyInboxException.badRequest(field + " 不能为空");
        }
        String value = raw.trim();
        if (value.length() > maxChars) {
            throw AutonomyInboxException.badRequest(
                    field + " 长度不能超过 " + maxChars + " 个字符");
        }
        return value;
    }

    private static long parsePositiveLong(String raw, String message) {
        if (raw == null || raw.isBlank()) {
            throw AutonomyInboxException.badRequest(message);
        }
        try {
            long value = Long.parseLong(raw);
            if (value < 1) {
                throw AutonomyInboxException.badRequest(message);
            }
            return value;
        } catch (NumberFormatException e) {
            throw AutonomyInboxException.badRequest(message);
        }
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }

    private String serializePayload(Map<String, Object> payload) {
        if (payload == null) {
            return null;
        }
        return writeJson(payload);
    }

    private String writeJson(Map<String, Object> payload) {
        try {
            return objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw AutonomyInboxException.badRequest("payload_json 序列化失败");
        }
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> parsePayload(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            Object value = objectMapper.readValue(json, Map.class);
            return value instanceof Map<?, ?> map ? (Map<String, Object>) map : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    private static String stringValue(Object value) {
        return value instanceof String text && !text.isBlank() ? text.trim() : null;
    }

    private AutonomyInboxItem toView(AgentInbox row) {
        return new AutonomyInboxItem(
                row.getId(),
                row.getGoalId(),
                row.getEventType(),
                row.getSource(),
                row.getSourceId(),
                parsePayload(row.getPayloadJson()),
                row.getStatus(),
                row.getAttempts(),
                row.getLastError(),
                row.getCreatedAt(),
                row.getUpdatedAt(),
                row.getProcessedAt());
    }

    private InternalAutonomyInboxItem toInternal(AgentInbox row) {
        return new InternalAutonomyInboxItem(
                row.getId(),
                row.getUserId(),
                row.getGoalId(),
                row.getEventType(),
                row.getSource(),
                row.getSourceId(),
                parsePayload(row.getPayloadJson()),
                row.getDedupeKey(),
                row.getStatus(),
                row.getAvailableAt(),
                row.getClaimedBy(),
                row.getLeaseUntil(),
                row.getAttempts(),
                row.getLastError(),
                row.getCreatedAt(),
                row.getUpdatedAt(),
                row.getProcessedAt());
    }

    /**
     * 同事务写 inbox 审计事件（payload 只含 id/枚举/短码）。
     *
     * <p>落 {@code agent_events}（K-EVENT）：user_id 取行归属、goal_id/inbox_id 直接落列，
     * 不再写 {@code task_events} 哨兵 {@code task_id=0}。</p>
     */
    private void appendEvent(AgentInbox row, String eventType, String semanticKey,
                             Map<String, Object> payload) {
        String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new IllegalStateException("inbox 事件 payload 序列化失败", e);
        }
        agentEventStore.append(row.getUserId(), eventType, payloadJson, semanticKey,
                row.getGoalId(), row.getId(), null);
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