package com.verbot.autonomy.center.dto;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * Autonomy Center 只读聚合视图（{@code contracts/openapi/java-api.yaml#AutonomyOverview}）。
 *
 * <p>口径与契约一致：</p>
 * <ul>
 *   <li>{@code active_goals}/{@code paused_goals}：本用户 {@code agent_goals.status} 计数；</li>
 *   <li>{@code pending_proposals}：{@code event_type=proposal AND status=pending}；</li>
 *   <li>{@code pending_inbox}：{@code status IN (pending, processing)}；</li>
 *   <li>{@code pending_outbox}/{@code failed_outbox}/{@code dead_outbox}：投递状态计数；</li>
 *   <li>{@code autonomy_paused}：user 作用域策略 {@code enabled=false}（即 pause-all 生效）；</li>
 *   <li>{@code next_action_at}：active 目标中最早的 {@code next_action_at}。</li>
 * </ul>
 *
 * <p>不含任何 claim/lease/dedupe 等内部字段；{@code *Json} 为对象。</p>
 */
public record AutonomyOverviewView(
        long activeGoals,
        long pausedGoals,
        long pendingProposals,
        long pendingInbox,
        long pendingOutbox,
        long failedOutbox,
        long deadOutbox,
        boolean autonomyPaused,
        String autonomyLevel,
        Map<String, Object> budgetJson,
        Map<String, Object> dndJson,
        LocalDateTime nextActionAt) {
}
