package com.verbot.autonomy.goal.dto;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 目标公共视图（{@code contracts/openapi/java-api.yaml#AutonomyGoal}）。
 *
 * <p><b>不含</b> {@code user_id}（归属只从 JWT 解析，不外泄）；{@code version} 供前端
 * 做乐观锁回传。{@code budget_json} 以对象返回（表中为 JSON 列）。</p>
 */
public record AutonomyGoalView(
        Long id,
        Long agentId,
        String title,
        String objective,
        String successCriteria,
        String status,
        Integer priority,
        String autonomyLevel,
        Map<String, Object> budgetJson,
        LocalDateTime nextActionAt,
        LocalDateTime expiresAt,
        Long currentTaskId,
        Integer version,
        LocalDateTime createdAt,
        LocalDateTime updatedAt) {
}