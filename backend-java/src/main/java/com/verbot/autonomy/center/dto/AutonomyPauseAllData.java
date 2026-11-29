package com.verbot.autonomy.center.dto;

/**
 * pause-all / resume-all 结果（{@code contracts/openapi/java-api.yaml#AutonomyPauseAllData}）。
 *
 * <p>{@code affected_goals}/{@code affected_policies} 是**本次实际变更**的行数：
 * 幂等重放（已是目标状态）返回 0，而不是当前总量。</p>
 */
public record AutonomyPauseAllData(
        boolean paused,
        int affectedGoals,
        int affectedPolicies) {
}
