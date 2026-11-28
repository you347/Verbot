package com.verbot.autonomy.policy.eval;

import java.time.LocalDateTime;
import java.util.Map;
import java.util.Objects;

/**
 * 策略评估入参快照（K-S）。
 *
 * <p>所有字段由调度器在评估前一次性读出（目标/策略/用量），{@link AutonomyPolicyEvaluator}
 * 不访问数据库、不读系统时钟，保证可重放与可单测。</p>
 *
 * @param now     本轮调度使用的“当前时间”
 * @param event   事件快照（goal_id/event_type/payload_json）
 * @param goal    目标快照；事件未关联目标或目标不存在时可为 null
 * @param policy  当前用户 user 作用域策略（未配置时服务层返回默认策略）
 * @param usage   用量快照（近 1 小时/当日已处理数、当前并发 processing 数）
 */
public record AutonomyPolicyInput(
        LocalDateTime now,
        EventSnapshot event,
        GoalSnapshot goal,
        PolicySnapshot policy,
        UsageSnapshot usage) {

    public AutonomyPolicyInput {
        Objects.requireNonNull(now, "now");
        Objects.requireNonNull(event, "event");
        Objects.requireNonNull(policy, "policy");
        Objects.requireNonNull(usage, "usage");
    }

    /** inbox 事件快照；{@code goalId} 为 null 表示事件本身未关联目标。 */
    public record EventSnapshot(Long goalId, String eventType, Map<String, Object> payload) {

        public EventSnapshot {
            Objects.requireNonNull(eventType, "eventType");
        }
    }

    /** {@code agent_goals} 行快照；{@code budgetJson} 已解析为对象。 */
    public record GoalSnapshot(
            Long id,
            String status,
            String autonomyLevel,
            Map<String, Object> budget,
            LocalDateTime expiresAt) {
    }

    /** user 作用域策略快照；DND/预算已解析为对象。 */
    public record PolicySnapshot(
            boolean enabled,
            String autonomyLevel,
            Map<String, Object> budget,
            Map<String, Object> dnd) {
    }

    /** 用量快照：只统计调度器处理过的非 proposal 事件。 */
    public record UsageSnapshot(long processedLastHour, long processedLastDay, long inFlight) {

        public UsageSnapshot {
            if (processedLastHour < 0 || processedLastDay < 0 || inFlight < 0) {
                throw new IllegalArgumentException("用量计数不能为负");
            }
        }
    }
}