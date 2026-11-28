package com.verbot.autonomy.policy.dto;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * user 作用域策略公共视图（{@code contracts/openapi/java-api.yaml#AutonomyPolicy}）。
 *
 * <p>未配置时返回默认策略（{@code id=null}、{@code version=0}、DND 22:00–08:00）。
 * 不含 {@code user_id}；{@code *Json} 为对象。</p>
 */
public record AutonomyPolicyView(
        Long id,
        String scopeType,
        Long scopeId,
        String autonomyLevel,
        Map<String, Object> allowedToolsJson,
        Map<String, Object> budgetJson,
        Map<String, Object> dndJson,
        boolean enabled,
        Integer version,
        LocalDateTime createdAt,
        LocalDateTime updatedAt) {
}