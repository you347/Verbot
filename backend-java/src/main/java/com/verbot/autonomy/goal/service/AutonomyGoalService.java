package com.verbot.autonomy.goal.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.dto.AutonomyGoalCreateRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalListData;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalView;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

/**
 * Autonomy 持久目标服务（K-J1 · AA-07）。
 *
 * <p><b>归属</b>：所有查询/更新都带 JWT 解析出的 {@code userId}；不存在与越权统一 404。</p>
 *
 * <p><b>状态机</b>：active/paused/achieved/abandoned；pause/resume/abandon 幂等（相同状态
 * 200 且不重复发事件、不递增 version）；非法迁移 409
 * {@code AUTONOMY_GOAL_STATE_CONFLICT}。{@code achieved/abandoned} 为终态。</p>
 *
 * <p><b>乐观锁</b>：PATCH 可带 {@code version}；服务端在行锁内校验并做条件 UPDATE
 * （{@code version = version + 1}），并发/陈旧版本 409 {@code AUTONOMY_VERSION_CONFLICT}。</p>
 *
 * <p><b>事件</b>：6 个 {@code goal_*} 与业务写入<b>同事务</b>（{@link AgentEventStore#append}，
 * fail-closed）。事件落在按 {@code user_id} 隔离的 {@code agent_events}（K-EVENT），
 * 不再使用 {@code task_events} 的哨兵 {@code task_id=0}。</p>
 *
 * <p><b>开关</b>：{@code verbot.autonomy.enabled=false} 只关闭调度/执行（K-S），
 * 不阻断用户 CRUD（契约明文要求）。</p>
 */
@Service
public class AutonomyGoalService {

    private static final Logger log = LoggerFactory.getLogger(AutonomyGoalService.class);

    private static final int DEFAULT_LIST_LIMIT = 20;

    private static final int MAX_LIST_LIMIT = 100;

    private static final int MAX_TITLE_CHARS = 255;

    private static final int DEFAULT_PRIORITY = 50;

    private static final String DEFAULT_AUTONOMY_LEVEL = "L2";

    private static final Set<String> AUTONOMY_LEVELS = Set.of("L0", "L1", "L2", "L3");

    private final AgentGoalMapper mapper;

    private final AgentEventStore agentEventStore;

    private final AutonomyProperties properties;

    private final ObjectMapper objectMapper;

    public AutonomyGoalService(AgentGoalMapper mapper, AgentEventStore agentEventStore,
                              AutonomyProperties properties, ObjectMapper objectMapper) {
        this.mapper = mapper;
        this.agentEventStore = agentEventStore;
        this.properties = properties;
        this.objectMapper = objectMapper;
    }

    // ==================================================================
    // 查询
    // ==================================================================

    /** 当前用户目标列表（keyset：created_at DESC, id DESC；status 可选过滤）。 */
    @Transactional(readOnly = true)
    public AutonomyGoalListData list(long userId, String statusRaw, String limitRaw,
                                     String cursorRaw) {
        String status = parseOptionalStatus(statusRaw);
        int limit = parseLimit(limitRaw);
        LocalDateTime cursorCreatedAt = null;
        Long cursorId = null;
        if (cursorRaw != null && !cursorRaw.isBlank()) {
            cursorId = parsePositiveLong(cursorRaw.trim(), "cursor 非法");
            cursorCreatedAt = mapper.selectCursorCreatedAt(cursorId, userId);
            if (cursorCreatedAt == null) {
                throw AutonomyGoalException.badRequest("cursor 非法");
            }
        }
        List<AgentGoal> rows = new ArrayList<>(mapper.selectUserGoals(userId, status,
                cursorCreatedAt, cursorId, limit + 1));
        boolean hasMore = rows.size() > limit;
        if (hasMore) {
            rows = new ArrayList<>(rows.subList(0, limit));
        }
        List<AutonomyGoalView> items = rows.stream().map(this::toView).toList();
        String nextCursor = hasMore && !rows.isEmpty()
                ? String.valueOf(rows.get(rows.size() - 1).getId()) : null;
        return new AutonomyGoalListData(items, nextCursor);
    }

    /** 目标详情：不存在/越权统一 404。 */
    @Transactional(readOnly = true)
    public AutonomyGoalView get(long userId, String idRaw) {
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        AgentGoal goal = mapper.selectOwned(id, userId);
        if (goal == null) {
            throw AutonomyGoalException.notFound();
        }
        return toView(goal);
    }

    // ==================================================================
    // 创建
    // ==================================================================

    /** 创建目标（status=active、version=1；同事务发 goal_created）。 */
    @Transactional
    public AutonomyGoalView create(long userId, AutonomyGoalCreateRequest request) {
        if (request == null) {
            throw AutonomyGoalException.badRequest("请求体不能为空");
        }
        String title = normalizeTitle(request.getTitle());
        String level = request.getAutonomyLevel() == null || request.getAutonomyLevel().isBlank()
                ? DEFAULT_AUTONOMY_LEVEL : parseAutonomyLevel(request.getAutonomyLevel());
        if (request.getAgentId() != null && request.getAgentId() <= 0) {
            throw AutonomyGoalException.badRequest("agent_id 非法");
        }
        int priority = request.getPriority() == null ? DEFAULT_PRIORITY : request.getPriority();
        String budgetJson = serializeBudget(request.getBudgetJson());

        // 创建配额：先锁用户行再计数，避免并发穿透 active 上限
        mapper.lockUser(userId);
        int maxActive = Math.max(1, properties.getGoals().getMaxActivePerUser());
        long activeCount = mapper.countActiveByUser(userId);
        if (activeCount >= maxActive) {
            throw AutonomyGoalException.conflict("AUTONOMY_GOAL_LIMIT_EXCEEDED",
                    "进行中的目标已达上限（" + maxActive + "）");
        }

        LocalDateTime now = LocalDateTime.now();
        AgentGoal goal = new AgentGoal();
        goal.setUserId(userId);
        goal.setAgentId(request.getAgentId());
        goal.setTitle(title);
        goal.setObjective(trimToNull(request.getObjective()));
        goal.setSuccessCriteria(request.getSuccessCriteria());
        goal.setStatus(AutonomyGoalStatus.ACTIVE.code());
        goal.setPriority(priority);
        goal.setAutonomyLevel(level);
        goal.setBudgetJson(budgetJson);
        goal.setNextActionAt(request.getNextActionAt());
        goal.setExpiresAt(request.getExpiresAt());
        goal.setVersion(1);
        goal.setCreatedAt(now);
        goal.setUpdatedAt(now);
        mapper.insert(goal);

        AgentGoal stored = mapper.selectOwned(goal.getId(), userId);
        appendGoalEvent(stored, "goal_created", "goal:" + stored.getId() + ":created",
                payload(stored, false));
        log.info("创建 autonomy 目标：goal_id={} user_id={} level={}",
                stored.getId(), userId, level);
        return toView(stored);
    }

    // ==================================================================
    // 更新（含状态机）
    // ==================================================================

    /**
     * 部分更新：status/title/success_criteria/priority/autonomy_level/budget_json/expires_at；
     * 相同状态幂等（200、无事件、version 不增）；非法迁移/版本冲突 409。
     */
    @Transactional
    public AutonomyGoalView patch(long userId, String idRaw, AutonomyGoalPatchRequest request) {
        long id = parsePositiveLong(idRaw == null ? null : idRaw.trim(), "id 非法");
        if (request == null) {
            throw AutonomyGoalException.badRequest("请求体不能为空");
        }
        AgentGoal current = mapper.selectOwnedForUpdate(id, userId);
        if (current == null) {
            throw AutonomyGoalException.notFound();
        }
        if (request.hasField("version") && request.getVersion() != null) {
            if (request.getVersion() < 1) {
                throw AutonomyGoalException.badRequest("version 必须 ≥ 1");
            }
            if (!Objects.equals(request.getVersion(), current.getVersion())) {
                throw AutonomyGoalException.conflict("AUTONOMY_VERSION_CONFLICT",
                        "目标版本已变化，请刷新后重试");
            }
        }

        AutonomyGoalStatus currentStatus = AutonomyGoalStatus.parse(current.getStatus());
        if (currentStatus == null) {
            // 理论上不会发生（服务端只写枚举值）；保守按冲突处理，不猜测
            throw AutonomyGoalException.conflict("AUTONOMY_GOAL_STATE_CONFLICT",
                    "目标状态非法（" + current.getStatus() + "）");
        }
        AutonomyGoalStatus targetStatus = currentStatus;
        boolean statusChanged = false;
        if (request.hasField("status")) {
            targetStatus = AutonomyGoalStatus.parse(request.getStatus());
            if (targetStatus == null) {
                throw AutonomyGoalException.badRequest("status 非法（active/paused/achieved/abandoned）");
            }
            if (targetStatus != currentStatus) {
                if (!AutonomyGoalStatus.canTransition(currentStatus, targetStatus)) {
                    throw AutonomyGoalException.conflict("AUTONOMY_GOAL_STATE_CONFLICT",
                            "非法状态迁移：" + currentStatus.code() + " → " + targetStatus.code());
                }
                statusChanged = true;
            }
        }

        String title = current.getTitle();
        if (request.hasField("title")) {
            title = normalizeTitle(request.getTitle());
        }
        String successCriteria = request.hasField("successCriteria")
                ? request.getSuccessCriteria() : current.getSuccessCriteria();
        int priority = current.getPriority() == null
                ? DEFAULT_PRIORITY : current.getPriority();
        if (request.hasField("priority")) {
            if (request.getPriority() == null) {
                throw AutonomyGoalException.badRequest("priority 不能为空");
            }
            priority = request.getPriority();
        }
        String level = current.getAutonomyLevel() == null
                ? DEFAULT_AUTONOMY_LEVEL : current.getAutonomyLevel();
        if (request.hasField("autonomyLevel")) {
            level = parseAutonomyLevel(request.getAutonomyLevel());
        }
        String budgetJson = current.getBudgetJson();
        if (request.hasField("budgetJson")) {
            Map<String, Object> currentBudget = parseBudget(current.getBudgetJson());
            if (!Objects.equals(currentBudget, request.getBudgetJson())) {
                budgetJson = serializeBudget(request.getBudgetJson());
            }
        }
        LocalDateTime expiresAt = request.hasField("expiresAt")
                ? request.getExpiresAt() : current.getExpiresAt();

        boolean changed = statusChanged
                || !Objects.equals(title, current.getTitle())
                || !Objects.equals(successCriteria, current.getSuccessCriteria())
                || !Objects.equals(priority, current.getPriority())
                || !Objects.equals(level, current.getAutonomyLevel())
                || !Objects.equals(budgetJson, current.getBudgetJson())
                || !Objects.equals(expiresAt, current.getExpiresAt());
        if (!changed) {
            // 幂等：重复相同状态/相同值 → 200，原样返回，不递增 version、不写事件
            return toView(current);
        }

        // K-02：暂停来源正式列。用户手动暂停写 user；其它迁移清空。
        // 非状态变更的 patch 保留原来源（否则改标题会把 pause_all 误标成 user）。
        String pausedBy = statusChanged
                ? (targetStatus == AutonomyGoalStatus.PAUSED ? "user" : null)
                : current.getPausedBy();
        int rows = mapper.updateOwned(id, userId, current.getVersion(), title, successCriteria,
                targetStatus.code(), pausedBy, priority, level, budgetJson, expiresAt);
        if (rows == 0) {
            throw AutonomyGoalException.conflict("AUTONOMY_VERSION_CONFLICT",
                    "目标版本已变化，请刷新后重试");
        }
        AgentGoal updated = mapper.selectOwned(id, userId);
        if (statusChanged) {
            String eventType = AutonomyGoalStatus.eventName(currentStatus, targetStatus);
            appendGoalEvent(updated, eventType,
                    AutonomyGoalStatus.semanticKey(id, targetStatus), payload(updated, false));
        } else {
            appendGoalEvent(updated, "goal_updated",
                    "goal:" + id + ":updated:" + updated.getVersion(), payload(updated, true));
        }
        log.info("更新 autonomy 目标：goal_id={} user_id={} status={} version={} event={}",
                id, userId, updated.getStatus(), updated.getVersion(),
                statusChanged ? "status" : "updated");
        return toView(updated);
    }

    // ==================================================================
    // 参数解析 / 视图 / 事件
    // ==================================================================

    private String parseOptionalStatus(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        AutonomyGoalStatus status = AutonomyGoalStatus.parse(raw);
        if (status == null) {
            throw AutonomyGoalException.badRequest(
                    "status 非法（active/paused/achieved/abandoned）");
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
            throw AutonomyGoalException.badRequest("limit 非法（1..100）");
        }
        if (limit < 1 || limit > MAX_LIST_LIMIT) {
            throw AutonomyGoalException.badRequest("limit 非法（1..100）");
        }
        return limit;
    }

    private String parseAutonomyLevel(String raw) {
        if (raw == null || raw.isBlank()) {
            throw AutonomyGoalException.badRequest("autonomy_level 非法（L0/L1/L2/L3）");
        }
        String normalized = raw.trim().toUpperCase(Locale.ROOT);
        if (!AUTONOMY_LEVELS.contains(normalized)) {
            throw AutonomyGoalException.badRequest("autonomy_level 非法（L0/L1/L2/L3）");
        }
        return normalized;
    }

    private String normalizeTitle(String raw) {
        if (raw == null) {
            throw AutonomyGoalException.badRequest("title 不能为空");
        }
        String trimmed = raw.trim();
        if (trimmed.isEmpty()) {
            throw AutonomyGoalException.badRequest("title 不能为空");
        }
        if (trimmed.length() > MAX_TITLE_CHARS) {
            throw AutonomyGoalException.badRequest("title 长度不能超过 255 个字符");
        }
        return trimmed;
    }

    private static long parsePositiveLong(String raw, String message) {
        if (raw == null || raw.isBlank()) {
            throw AutonomyGoalException.badRequest(message);
        }
        try {
            long value = Long.parseLong(raw);
            if (value < 1) {
                throw AutonomyGoalException.badRequest(message);
            }
            return value;
        } catch (NumberFormatException e) {
            throw AutonomyGoalException.badRequest(message);
        }
    }

    private static String trimToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }

    private String serializeBudget(Map<String, Object> budget) {
        if (budget == null) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(budget);
        } catch (RuntimeException e) {
            throw AutonomyGoalException.badRequest("budget_json 序列化失败");
        }
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> parseBudget(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            return objectMapper.readValue(json, Map.class);
        } catch (RuntimeException e) {
            return null;
        }
    }

    private AutonomyGoalView toView(AgentGoal goal) {
        return new AutonomyGoalView(
                goal.getId(),
                goal.getAgentId(),
                goal.getTitle(),
                goal.getObjective(),
                goal.getSuccessCriteria(),
                goal.getStatus(),
                goal.getPriority(),
                goal.getAutonomyLevel(),
                parseBudget(goal.getBudgetJson()),
                goal.getNextActionAt(),
                goal.getExpiresAt(),
                goal.getCurrentTaskId(),
                goal.getVersion(),
                goal.getCreatedAt(),
                goal.getUpdatedAt());
    }

    private Map<String, Object> payload(AgentGoal goal, boolean withVersion) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("goal_id", goal.getId());
        payload.put("status", goal.getStatus());
        if (withVersion) {
            payload.put("version", goal.getVersion());
        }
        return payload;
    }

    /**
     * 同事务写 goal 审计事件（payload 只含 id/枚举/版本；正文不入事件）。
     *
     * <p>落 {@code agent_events} 并按 {@code user_id}/{@code goal_id} 归属；事件写入失败会抛出
     * 并随业务事务回滚（关键事件 fail-closed）。</p>
     */
    private void appendGoalEvent(AgentGoal goal, String eventType, String semanticKey,
                                 Map<String, Object> payload) {
        String payloadJson;
        try {
            payloadJson = objectMapper.writeValueAsString(payload);
        } catch (RuntimeException e) {
            throw new IllegalStateException("goal 事件 payload 序列化失败", e);
        }
        agentEventStore.append(goal.getUserId(), eventType, payloadJson, semanticKey,
                goal.getId(), null, null);
    }
}