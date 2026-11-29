package com.verbot.autonomy.loop;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.LocalDateTime;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.Map;
import java.util.concurrent.ThreadLocalRandom;

/**
 * K2-LOOP：有界目标续跑协调器。
 *
 * <p>只处理 {@code task_done}：校验当前任务/最新 run/目标状态后，有限推进
 * {@code next_action_at} 或转提案。自动续跑仅 L3 且显式开关开启；不自动宣称目标达成。</p>
 */
@Component
public class GoalLoopCoordinator {

    private static final Logger log = LoggerFactory.getLogger(GoalLoopCoordinator.class);

    private final AutonomyProperties properties;
    private final AgentGoalMapper goalMapper;
    private final AutonomyTriggerMapper triggerMapper;
    private final ObjectMapper objectMapper;

    public GoalLoopCoordinator(AutonomyProperties properties,
                               AgentGoalMapper goalMapper,
                               AutonomyTriggerMapper triggerMapper,
                               ObjectMapper objectMapper) {
        this.properties = properties;
        this.goalMapper = goalMapper;
        this.triggerMapper = triggerMapper;
        this.objectMapper = objectMapper;
    }

    public enum Action {
        CONTINUE,
        PROPOSE,
        DROP
    }

    public record Decision(Action action, String reason, LocalDateTime nextActionAt) {
        public static Decision of(Action action, String reason) {
            return new Decision(action, reason, null);
        }
    }

    @Transactional
    public Decision reflect(InternalAutonomyInboxItem event, AgentGoal goal, LocalDateTime now) {
        if (event == null || goal == null || goal.getId() == null || goal.getUserId() == null) {
            return Decision.of(Action.DROP, "no_goal");
        }
        AgentGoal locked = goalMapper.selectOwnedForUpdate(goal.getId(), goal.getUserId());
        if (locked == null) {
            return Decision.of(Action.DROP, "goal_not_found");
        }
        goal = locked;
        if (!"active".equalsIgnoreCase(goal.getStatus())) {
            return Decision.of(Action.DROP, "goal_not_active");
        }
        if (goal.getExpiresAt() != null && !goal.getExpiresAt().isAfter(now)) {
            return Decision.of(Action.DROP, "goal_expired");
        }

        Map<String, Object> payload = event.payloadJson() == null ? Map.of() : event.payloadJson();
        Long taskId = asLong(payload.get("task_id"));
        String runId = asText(payload.get("run_id"));
        String taskStatus = asText(payload.get("task_status"));
        if (taskId == null || !StringUtils.hasText(runId) || !StringUtils.hasText(taskStatus)) {
            return Decision.of(Action.DROP, "invalid_task_done");
        }
        if (!ObjectsEquals(goal.getCurrentTaskId(), taskId)) {
            return Decision.of(Action.DROP, "stale_current_task");
        }

        Map<String, Object> run = triggerMapper.selectLatestRun(taskId);
        if (run == null || !runId.equals(asText(run.get("run_id")))
                || !ObjectsEquals(asLong(run.get("goal_id")), goal.getId())) {
            return Decision.of(Action.DROP, "stale_run");
        }

        Map<String, Object> state = readState(goal.getLoopStateJson());
        if (runId.equals(asText(state.get("last_handled_run_id")))) {
            return Decision.of(Action.DROP, "already_reflected");
        }
        state.put("last_handled_run_id", runId);

        if (!"done".equalsIgnoreCase(taskStatus)
                || !"ended".equalsIgnoreCase(asText(run.get("state")))
                || !"completed".equalsIgnoreCase(asText(run.get("ended_reason")))) {
            return persist(goal, state, Action.PROPOSE, "task_not_completed", null, now);
        }
        if (!"L3".equalsIgnoreCase(goal.getAutonomyLevel())) {
            return persist(goal, state, Action.PROPOSE, "loop_requires_l3", null, now);
        }
        if (!StringUtils.hasText(goal.getSuccessCriteria())) {
            return persist(goal, state, Action.PROPOSE, "success_criteria_missing", null, now);
        }
        String report = asText(run.get("report_summary"));
        if (!StringUtils.hasText(report)) {
            return persist(goal, state, Action.PROPOSE, "report_missing", null, now);
        }

        int continuations = asInt(state.get("auto_continuations"));
        int noProgressLimit = Math.max(1, properties.getLoop().getNoProgressLimit());
        String evidenceHash = sha256(taskStatus + "|" + asText(run.get("ended_reason")) + "|" + report);
        int noProgress = evidenceHash.equals(asText(state.get("last_evidence_hash")))
                ? asInt(state.get("no_progress_count")) + 1 : 0;
        state.put("last_evidence_hash", evidenceHash);
        state.put("no_progress_count", noProgress);

        int maxContinuations = Math.max(0, properties.getLoop().getMaxAutoContinuations());
        if (continuations >= maxContinuations) {
            return persist(goal, state, Action.PROPOSE, "continuation_limit", null, now);
        }
        if (noProgress >= noProgressLimit) {
            return persist(goal, state, Action.PROPOSE, "no_progress", null, now);
        }

        LocalDateTime nextActionAt = nextActionAt(now);
        if (goal.getExpiresAt() != null && !nextActionAt.isBefore(goal.getExpiresAt())) {
            return persist(goal, state, Action.PROPOSE, "next_action_after_expiry", null, now);
        }
        state.put("auto_continuations", continuations + 1);
        Decision decision = persist(goal, state, Action.CONTINUE, "bounded_continue", nextActionAt, now);
        if (decision.action() == Action.CONTINUE) {
            log.info("K2-LOOP 安排下一步：goal_id={} task_id={} run_id={} count={} next={}",
                    goal.getId(), taskId, runId, continuations + 1, nextActionAt);
        }
        return decision;
    }

    private Decision persist(AgentGoal goal, Map<String, Object> state, Action action,
                             String reason, LocalDateTime nextActionAt, LocalDateTime now) {
        state.put("verdict", action.name().toLowerCase());
        state.put("reason", reason);
        state.put("updated_at", now.toString());
        String json;
        try {
            json = objectMapper.writeValueAsString(state);
        } catch (Exception e) {
            log.warn("K2-LOOP 状态序列化失败：goal_id={} reason={}", goal.getId(), e.getMessage());
            return Decision.of(Action.PROPOSE, "loop_state_serialize_failed");
        }
        int rows = triggerMapper.updateLoopState(goal.getId(), goal.getUserId(),
                goal.getVersion() == null ? 0 : goal.getVersion(), json, nextActionAt);
        if (rows == 0 && action == Action.CONTINUE) {
            return Decision.of(Action.PROPOSE, "loop_version_conflict");
        }
        return new Decision(action, reason, nextActionAt);
    }

    private LocalDateTime nextActionAt(LocalDateTime now) {
        int min = Math.max(1, properties.getLoop().getMinIntervalMinutes());
        int max = Math.max(min, properties.getLoop().getMaxIntervalMinutes());
        double fraction = ThreadLocalRandom.current().nextDouble();
        return now.plusMinutes(min + (long) ((max - min) * fraction));
    }

    private Map<String, Object> readState(String json) {
        if (!StringUtils.hasText(json)) {
            return new HashMap<>();
        }
        try {
            Map<String, Object> parsed = objectMapper.readValue(json, Map.class);
            return parsed == null ? new HashMap<>() : new HashMap<>(parsed);
        } catch (Exception e) {
            log.warn("K2-LOOP 状态解析失败，按空状态继续：{}", e.getMessage());
            return new HashMap<>();
        }
    }

    private static boolean ObjectsEquals(Long left, Long right) {
        return left != null && left.equals(right);
    }

    private static Long asLong(Object value) {
        if (value instanceof Number number) return number.longValue();
        if (value instanceof String text && StringUtils.hasText(text)) {
            try { return Long.parseLong(text.trim()); } catch (NumberFormatException ignored) { return null; }
        }
        return null;
    }

    private static int asInt(Object value) {
        Long parsed = asLong(value);
        return parsed == null ? 0 : parsed.intValue();
    }

    private static String asText(Object value) {
        if (value == null) return null;
        String text = value.toString().trim();
        return text.isEmpty() ? null : text;
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
