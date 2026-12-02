package com.verbot.autonomy.trigger.service;

import com.verbot.autonomy.goal.achieved.GoalAchievedService;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.trigger.dto.AutonomyTriggerSummary;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 任务终态触发器（K2-TRIGGER · AA-15）。
 *
 * <p><b>单一扫描口径</b>：{@link AutonomyTriggerMapper#selectRecentTerminalRuns} 只返回
 * 「tasks 终态（done/error/cancelled） + 当前 run（最大 attempt_no）已结束 +
 * run.goal_id 非空」的任务；无 goal 的普通用户任务天然不入选，因此不会产生自主事件。</p>
 *
 * <p><b>写入</b>：每行写一条 {@code agent_inbox} 事件
 * {@code event_type=task_done}、{@code source=task}、
 * {@code source_id=task:{taskId}:run:{runId}:{status}}。去重键由 inbox service 统一计算：
 * {@code sha256(task_done|task|task:{id}:run:{run}:{status}|user)}；重复扫描命中已有行时
 * 返回 {@code deduplicated=true}，不新建、不覆盖首写字段。</p>
 *
 * <p><b>开关</b>：{@code verbot.autonomy.enabled=false} 时轮询立即返回，
 * {@link #runOnce()} 返回 disabled 摘要且不访问数据库（零副作用）。</p>
 *
 * <p><b>P2-01 自动达成</b>：同一轮扫描内，对 {@code task_status=done} 的行追加一次
 * {@link GoalAchievedService#consider} 判定（仅在
 * {@code verbot.autonomy.goal.achieved-evaluator.enabled=true} 时调用；关闭时不加载目标/run）。
 * evaluator 只读结构化证据，重复扫描因目标已终态而不再迁移/发事件；单条失败只记 warn，
 * 不影响 {@link AutonomyTriggerSummary} 的既有计数语义。</p>
 *
 * <p><b>扫描窗口</b>：取 {@code max(task-scan-ms × 3, 5 分钟)} 的回看窗口，
 * 允许上一轮延迟/重启后补扫；更早的终态任务不回溯（避免上线首轮洪水），需要补历史时
 * 由运维手工写入事件。单轮上限 {@value #MAX_SCAN_ROWS} 行。</p>
 */
@Component
public class TaskCompletionTrigger {

    private static final Logger log = LoggerFactory.getLogger(TaskCompletionTrigger.class);

    public static final String EVENT_TYPE = "task_done";

    public static final String SOURCE = "task";

    private static final int MAX_SCAN_ROWS = 100;

    private static final long MIN_LOOKBACK_MS = 300_000L;

    private static final long LOOKBACK_MULTIPLIER = 3L;

    private final AutonomyProperties properties;

    private final AutonomyTriggerMapper triggerMapper;

    private final AutonomyInboxService inboxService;

    private final GoalAchievedService goalAchievedService;

    public TaskCompletionTrigger(AutonomyProperties properties,
                                 AutonomyTriggerMapper triggerMapper,
                                 AutonomyInboxService inboxService,
                                 GoalAchievedService goalAchievedService) {
        this.properties = properties;
        this.triggerMapper = triggerMapper;
        this.inboxService = inboxService;
        this.goalAchievedService = goalAchievedService;
    }

    /** Spring 定时入口：关闭时立即返回（零副作用、零 DB 调用）。 */
    @Scheduled(fixedDelayString = "${verbot.autonomy.trigger.task-scan-ms:30000}",
            initialDelayString = "${verbot.autonomy.trigger.initial-delay-ms:45000}")
    public void poll() {
        if (!properties.isEnabled()) {
            return;
        }
        try {
            AutonomyTriggerSummary summary = runOnce();
            if (summary.scanned() > 0) {
                log.info("autonomy 任务终态触发：scanned={} created={} deduplicated={}"
                                + " skipped={} failed={}",
                        summary.scanned(), summary.created(), summary.deduplicated(),
                        summary.skipped(), summary.failed());
            }
        } catch (RuntimeException e) {
            // 轮询异常不能让调度线程死掉
            log.error("autonomy 任务终态触发轮询失败", e);
        }
    }

    /**
     * 执行一轮扫描（同步、可测试）。关闭时返回 disabled 摘要且不访问任何依赖。
     */
    public AutonomyTriggerSummary runOnce() {
        if (!properties.isEnabled()) {
            return AutonomyTriggerSummary.disabledSummary();
        }
        LocalDateTime now = LocalDateTime.now();
        List<Map<String, Object>> rows = triggerMapper.selectRecentTerminalRuns(
                now.minusNanos(lookbackMs() * 1_000_000L), MAX_SCAN_ROWS);

        int scanned = rows == null ? 0 : rows.size();
        int created = 0;
        int deduplicated = 0;
        int skipped = 0;
        int failed = 0;

        if (rows != null) {
            for (Map<String, Object> row : rows) {
                Long taskId = asLong(row.get("task_id"));
                Long userId = asLong(row.get("user_id"));
                Long goalId = asLong(row.get("goal_id"));
                String runId = asText(row.get("run_id"));
                String taskStatus = asText(row.get("task_status"));
                if (taskId == null || userId == null || userId < 1
                        || goalId == null || goalId < 1
                        || !StringUtils.hasText(runId)
                        || !StringUtils.hasText(taskStatus)) {
                    // 无 goal / 字段残缺：不写自主事件
                    skipped++;
                    continue;
                }
                try {
                    InternalAutonomyInboxEventData data = inboxService.createEvent(
                            toRequest(taskId, userId, goalId, runId, taskStatus,
                                    row.get("ended_at")));
                    if (data != null && data.deduplicated()) {
                        deduplicated++;
                    } else {
                        created++;
                    }
                } catch (RuntimeException e) {
                    failed++;
                    log.warn("task_done 事件写入失败：task_id={} run_id={} user_id={} reason={}",
                            taskId, runId, userId, e.getMessage());
                }
                considerAchievement(userId, goalId, taskId, runId, taskStatus);
            }
        }
        return new AutonomyTriggerSummary(false, scanned, created, deduplicated,
                skipped, failed);
    }

    /**
     * P2-01：同一轮扫描内对已完成任务追加一次达成判定。
     *
     * <p>只在 {@code achieved-evaluator.enabled=true} 且任务终态为 {@code done} 时调用；
     * 关闭时直接返回（不加载目标/run，保持 P2-01 之前的零行为变化）。单条异常只记 warn，
     * 不改变本轮 summary 计数（summary 仍只描述 inbox 事件写入）。</p>
     */
    private void considerAchievement(long userId, long goalId, long taskId, String runId,
                                     String taskStatus) {
        if (!properties.getGoal().getAchievedEvaluator().isEnabled()
                || !"done".equalsIgnoreCase(taskStatus)) {
            return;
        }
        try {
            goalAchievedService.consider(userId, goalId, taskId, runId);
        } catch (RuntimeException e) {
            log.warn("P2-01 自动达成判定失败：task_id={} run_id={} user_id={} reason={}",
                    taskId, runId, userId, e.getMessage());
        }
    }

    private InternalAutonomyInboxEventRequest toRequest(long taskId, long userId, long goalId,
                                                       String runId, String taskStatus,
                                                       Object endedAt) {
        InternalAutonomyInboxEventRequest request = new InternalAutonomyInboxEventRequest();
        request.setUserId(userId);
        request.setGoalId(goalId);
        request.setEventType(EVENT_TYPE);
        request.setSource(SOURCE);
        request.setSourceId("task:" + taskId + ":run:" + runId + ":" + taskStatus);

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("task_id", taskId);
        payload.put("risk", "medium");
        payload.put("run_id", runId);
        payload.put("task_status", taskStatus);
        payload.put("goal_id", goalId);
        String endedAtText = timestampText(endedAt);
        if (endedAtText != null) {
            payload.put("ended_at", endedAtText);
        }
        payload.put("summary", "任务 #" + taskId + " 已结束（" + taskStatus + "）");
        request.setPayloadJson(payload);
        return request;
    }

    private long lookbackMs() {
        long scanMs = Math.max(1L, properties.getTrigger().getTaskScanMs());
        return Math.max(MIN_LOOKBACK_MS, scanMs * LOOKBACK_MULTIPLIER);
    }

    private static Long asLong(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        if (value instanceof String text && StringUtils.hasText(text)) {
            try {
                return Long.parseLong(text.trim());
            } catch (NumberFormatException e) {
                return null;
            }
        }
        return null;
    }

    private static String asText(Object value) {
        if (value == null) {
            return null;
        }
        String text = value.toString().trim();
        return text.isEmpty() ? null : text;
    }

    private static String timestampText(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof LocalDateTime dateTime) {
            return dateTime.toString();
        }
        if (value instanceof java.sql.Timestamp timestamp) {
            return timestamp.toLocalDateTime().toString();
        }
        if (value instanceof java.util.Date date) {
            return new java.sql.Timestamp(date.getTime()).toLocalDateTime().toString();
        }
        return asText(value);
    }
}