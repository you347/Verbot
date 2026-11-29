package com.verbot.autonomy.trigger.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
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
 * 目标定时触发器（K2-TRIGGER · AA-15）。
 *
 * <p><b>扫描口径</b>：{@link AutonomyTriggerMapper#selectDueGoals} 只返回
 * {@code status=active}、{@code next_action_at<=now} 且未过期的目标；<b>只读</b>，
 * 不推进 {@code next_action_at}（何时推进由目标更新/用户/后续 Reflect 决定）。</p>
 *
 * <p><b>写入</b>：每个到期目标写一条 {@code agent_inbox} 事件
 * {@code event_type=timer}、{@code source=goal}、
 * {@code source_id=goal:{goalId}:next:{next_action_at}}。去重键
 * {@code sha256(timer|goal|goal:{id}:next:{next_action_at}|user)} 含目标与到期时刻，
 * 同一 {@code next_action_at} 重复扫描只命中已有行（{@code deduplicated=true}）；
 * 目标更新到新的 {@code next_action_at} 后自然产生新事件。</p>
 *
 * <p><b>开关</b>：{@code verbot.autonomy.enabled=false} 时轮询立即返回，
 * {@link #runOnce()} 返回 disabled 摘要且不访问数据库（零副作用）。</p>
 *
 * <p><b>重复到期</b>：若用户长期不处理且 {@code next_action_at} 保持不变，
 * 同一事件只保留一条 pending，不会每 30 秒刷一条；处理完该事件后若目标仍未推进，
 * 需要用户/Reflect 更新 {@code next_action_at} 才会再次触发。</p>
 */
@Component
public class GoalTimerTrigger {

    private static final Logger log = LoggerFactory.getLogger(GoalTimerTrigger.class);

    public static final String EVENT_TYPE = "timer";

    public static final String SOURCE = "goal";

    private static final int MAX_SCAN_ROWS = 100;

    private final AutonomyProperties properties;

    private final AutonomyTriggerMapper triggerMapper;

    private final AutonomyInboxService inboxService;

    public GoalTimerTrigger(AutonomyProperties properties,
                            AutonomyTriggerMapper triggerMapper,
                            AutonomyInboxService inboxService) {
        this.properties = properties;
        this.triggerMapper = triggerMapper;
        this.inboxService = inboxService;
    }

    /** Spring 定时入口：关闭时立即返回（零副作用、零 DB 调用）。 */
    @Scheduled(fixedDelayString = "${verbot.autonomy.trigger.timer-scan-ms:30000}",
            initialDelayString = "${verbot.autonomy.trigger.initial-delay-ms:45000}")
    public void poll() {
        if (!properties.isEnabled()) {
            return;
        }
        try {
            AutonomyTriggerSummary summary = runOnce();
            if (summary.scanned() > 0) {
                log.info("autonomy 目标定时触发：scanned={} created={} deduplicated={}"
                                + " skipped={} failed={}",
                        summary.scanned(), summary.created(), summary.deduplicated(),
                        summary.skipped(), summary.failed());
            }
        } catch (RuntimeException e) {
            // 轮询异常不能让调度线程死掉
            log.error("autonomy 目标定时触发轮询失败", e);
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
        List<AgentGoal> goals = triggerMapper.selectDueGoals(now, MAX_SCAN_ROWS);

        int scanned = goals == null ? 0 : goals.size();
        int created = 0;
        int deduplicated = 0;
        int skipped = 0;
        int failed = 0;

        if (goals != null) {
            for (AgentGoal goal : goals) {
                if (goal == null || goal.getId() == null || goal.getId() < 1
                        || goal.getUserId() == null || goal.getUserId() < 1
                        || goal.getNextActionAt() == null) {
                    skipped++;
                    continue;
                }
                try {
                    InternalAutonomyInboxEventData data = inboxService.createEvent(
                            toRequest(goal));
                    if (data != null && data.deduplicated()) {
                        deduplicated++;
                    } else {
                        created++;
                    }
                } catch (RuntimeException e) {
                    failed++;
                    log.warn("timer 事件写入失败：goal_id={} user_id={} reason={}",
                            goal.getId(), goal.getUserId(), e.getMessage());
                }
            }
        }
        return new AutonomyTriggerSummary(false, scanned, created, deduplicated,
                skipped, failed);
    }

    private InternalAutonomyInboxEventRequest toRequest(AgentGoal goal) {
        InternalAutonomyInboxEventRequest request = new InternalAutonomyInboxEventRequest();
        request.setUserId(goal.getUserId());
        request.setGoalId(goal.getId());
        request.setEventType(EVENT_TYPE);
        request.setSource(SOURCE);
        request.setSourceId("goal:" + goal.getId() + ":next:" + goal.getNextActionAt());

        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("goal_id", goal.getId());
        payload.put("risk", "low");
        payload.put("next_action_at", goal.getNextActionAt().toString());
        if (StringUtils.hasText(goal.getAutonomyLevel())) {
            payload.put("autonomy_level", goal.getAutonomyLevel().trim());
        }
        String title = StringUtils.hasText(goal.getTitle()) ? goal.getTitle().trim() : null;
        payload.put("summary", title == null
                ? "目标 #" + goal.getId() + " 到期"
                : "目标「" + title + "」到期（next_action_at=" + goal.getNextActionAt() + "）");
        request.setPayloadJson(payload);
        return request;
    }
}