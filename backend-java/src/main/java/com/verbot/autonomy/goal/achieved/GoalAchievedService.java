package com.verbot.autonomy.goal.achieved;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.goal.service.AutonomyGoalException;
import com.verbot.autonomy.goal.service.AutonomyGoalService;
import com.verbot.autonomy.goal.service.AutonomyGoalStatus;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * P2-01 自动目标达成 evaluator 的编排层（可测、只读扫描 + 复用目标服务写入）。
 *
 * <p><b>开关</b>：{@code verbot.autonomy.goal.achieved-evaluator.enabled=false}（默认）时
 * {@link #consider} 在任何依赖调用之前返回 {@code disabled}，零 DB 读、零写。</p>
 *
 * <p><b>证据来源</b>：{@link AgentGoalMapper#selectOwned} 读目标，
 * {@link AutonomyTriggerMapper#selectLatestRun} 读该任务<b>最新 attempt</b> 的 run 行；
 * 判定本身由纯函数 {@link GoalAchievedEvaluator} 完成。不读取 inbox payload / 聊天正文。</p>
 *
 * <p><b>写入</b>：判定通过后调用既有 {@link AutonomyGoalService#patch}（行锁 + 状态机 +
 * 同事务事件）。事件 {@code goal_achieved} 的语义键为 {@code goal:{id}:achieved}，
 * 由 {@code AgentEventStore} 二次吸收；目标已终态时 evaluator 直接返回
 * {@code goal_not_active}，因此重复扫描不会重复迁移/重复事件。</p>
 *
 * <p><b>失败边界</b>：目标状态/版本冲突只记 warn 并返回拒绝结果，不向上抛出——扫描入口
 * 按条隔离异常；其余运行时异常交由调用方隔离。</p>
 */
@Component
public class GoalAchievedService {

    private static final Logger log = LoggerFactory.getLogger(GoalAchievedService.class);

    public static final String REASON_DISABLED = "disabled";

    public static final String REASON_GOAL_NOT_FOUND = "goal_not_found";

    public static final String REASON_PATCH_REJECTED = "goal_patch_rejected";

    private final AutonomyProperties properties;

    private final AgentGoalMapper goalMapper;

    private final AutonomyTriggerMapper triggerMapper;

    private final GoalAchievedEvaluator evaluator;

    private final AutonomyGoalService goalService;

    public GoalAchievedService(AutonomyProperties properties,
                               AgentGoalMapper goalMapper,
                               AutonomyTriggerMapper triggerMapper,
                               GoalAchievedEvaluator evaluator,
                               AutonomyGoalService goalService) {
        this.properties = properties;
        this.goalMapper = goalMapper;
        this.triggerMapper = triggerMapper;
        this.evaluator = evaluator;
        this.goalService = goalService;
    }

    /** 单条判定结果；{@code achieved=true} 仅当目标已被状态机真正置为 achieved。 */
    public record Outcome(boolean achieved, String reason, String runId) {

        static Outcome disabled() {
            return new Outcome(false, REASON_DISABLED, null);
        }

        static Outcome rejected(String reason, String runId) {
            return new Outcome(false, reason, runId);
        }

        static Outcome achieved(String runId) {
            return new Outcome(true, GoalAchievedEvaluator.REASON_ACHIEVED, runId);
        }
    }

    /** 配置是否开启（调用方用于在关闭时彻底跳过本服务，保证零行为变化）。 */
    public boolean isEnabled() {
        return properties.getGoal().getAchievedEvaluator().isEnabled();
    }

    /**
     * 对一条“任务已完成”扫描行做达成判定；可重复调用（幂等）。
     *
     * @param userId  归属用户（来自扫描行，不采信外部自报）
     * @param goalId  目标 id
     * @param taskId  关联任务 id
     * @param runId   扫描行携带的 run_id（必须是该任务最新 attempt）
     */
    public Outcome consider(long userId, long goalId, long taskId, String runId) {
        return consider(userId, goalId, taskId, runId, LocalDateTime.now());
    }

    /** 可注入时钟版本（测试用）。 */
    public Outcome consider(long userId, long goalId, long taskId, String runId,
                            LocalDateTime now) {
        if (!isEnabled()) {
            return Outcome.disabled();
        }
        AgentGoal goal = goalMapper.selectOwned(goalId, userId);
        if (goal == null) {
            return Outcome.rejected(REASON_GOAL_NOT_FOUND, trimToNull(runId));
        }
        GoalAchievedEvaluator.RunEvidence run = toRunEvidence(
                triggerMapper.selectLatestRun(taskId), taskId);
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                toGoalEvidence(goal), run, runId, now, settings());
        if (!verdict.achieved()) {
            log.debug("P2-01 达成拒绝：goal_id={} task_id={} run_id={} reason={}",
                    goalId, taskId, runId, verdict.reason());
            return Outcome.rejected(verdict.reason(), verdict.runId());
        }

        AutonomyGoalPatchRequest patch = new AutonomyGoalPatchRequest();
        patch.setStatus(AutonomyGoalStatus.ACHIEVED.code());
        try {
            goalService.patch(userId, String.valueOf(goalId), patch);
        } catch (AutonomyGoalException e) {
            // 终态/版本冲突：不覆盖、不重试；目标保持原状态
            log.warn("P2-01 达成写入被目标状态机拒绝：goal_id={} task_id={} run_id={}"
                            + " reason_code={}",
                    goalId, taskId, verdict.runId(), e.getReasonCode());
            return Outcome.rejected(REASON_PATCH_REJECTED + ":"
                    + (e.getReasonCode() == null ? "unknown" : e.getReasonCode()),
                    verdict.runId());
        }
        log.info("P2-01 目标自动达成：goal_id={} user_id={} task_id={} run_id={}",
                goalId, userId, taskId, verdict.runId());
        return Outcome.achieved(verdict.runId());
    }

    private GoalAchievedEvaluator.Settings settings() {
        AutonomyProperties.Goal.AchievedEvaluator config =
                properties.getGoal().getAchievedEvaluator();
        return new GoalAchievedEvaluator.Settings(
                config.getMinReportChars(), config.getMaxRunAgeMinutes());
    }

    private static GoalAchievedEvaluator.GoalEvidence toGoalEvidence(AgentGoal goal) {
        return new GoalAchievedEvaluator.GoalEvidence(
                goal.getId(), goal.getUserId(), goal.getStatus(), goal.getSuccessCriteria(),
                goal.getCurrentTaskId(), goal.getExpiresAt());
    }

    private static GoalAchievedEvaluator.RunEvidence toRunEvidence(Map<String, Object> row,
                                                                  long taskId) {
        if (row == null) {
            return null;
        }
        return new GoalAchievedEvaluator.RunEvidence(
                asText(row.get("run_id")),
                asLong(row.get("task_id")) == null ? taskId : asLong(row.get("task_id")),
                asLong(row.get("goal_id")),
                asInt(row.get("attempt_no")),
                asText(row.get("state")),
                asText(row.get("ended_reason")),
                asText(row.get("report_status")),
                asText(row.get("report_summary")),
                asDateTime(row.get("ended_at")));
    }

    private static Long asLong(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value instanceof String text && !text.isBlank()) {
            try {
                return Long.parseLong(text.trim());
            } catch (NumberFormatException e) {
                return null;
            }
        }
        return null;
    }

    private static Integer asInt(Object value) {
        Long parsed = asLong(value);
        return parsed == null ? null : parsed.intValue();
    }

    private static String asText(Object value) {
        if (value == null) {
            return null;
        }
        String text = value.toString().trim();
        return text.isEmpty() ? null : text;
    }

    private static LocalDateTime asDateTime(Object value) {
        if (value instanceof LocalDateTime dateTime) {
            return dateTime;
        }
        if (value instanceof java.sql.Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        if (value instanceof java.util.Date date) {
            return new java.sql.Timestamp(date.getTime()).toLocalDateTime();
        }
        return null;
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}