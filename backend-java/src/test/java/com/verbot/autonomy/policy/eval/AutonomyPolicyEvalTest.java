package com.verbot.autonomy.policy.eval;

import com.verbot.autonomy.goal.config.AutonomyProperties;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 纯策略评估测试（K-S）：DND 跨午夜/普通窗口、等级/风险、状态、过期、频率、预算、并发。
 *
 * <p>不启动 Spring、不连数据库；{@link AutonomyPolicyEvaluator} 只吃
 * {@link AutonomyPolicyInput} 快照。</p>
 */
class AutonomyPolicyEvalTest {

    private static final LocalDateTime NOON = LocalDateTime.of(2026, 11, 29, 12, 0);

    private static final long GOAL_ID = 10L;

    private final AutonomyPolicyEvaluator evaluator =
            new AutonomyPolicyEvaluator(new AutonomyProperties());

    // ==================================================================
    // DND
    // ==================================================================

    @Test
    @DisplayName("DND 默认 22:00–08:00 跨午夜：23:00/07:30 延后，08:00/21:59 放行")
    void dndDefaultsCrossMidnight() {
        LocalDateTime night = LocalDateTime.of(2026, 11, 29, 23, 0);
        AutonomyPolicyDecision nightDecision = evaluator.evaluate(activeLowRisk(night, null));
        assertEquals(AutonomyPolicyAction.DEFER, nightDecision.action());
        assertEquals("dnd", nightDecision.reasonCode());
        assertEquals(LocalDateTime.of(2026, 11, 30, 8, 0), nightDecision.deferUntil());

        LocalDateTime morning = LocalDateTime.of(2026, 11, 29, 7, 30);
        AutonomyPolicyDecision morningDecision =
                evaluator.evaluate(activeLowRisk(morning, null));
        assertEquals(AutonomyPolicyAction.DEFER, morningDecision.action());
        assertEquals(LocalDateTime.of(2026, 11, 29, 8, 0), morningDecision.deferUntil());

        assertEquals(AutonomyPolicyAction.EXECUTE,
                evaluator.evaluate(activeLowRisk(LocalDateTime.of(2026, 11, 29, 8, 0),
                        null)).action(), "08:00 为结束边界（不含）");
        assertEquals(AutonomyPolicyAction.EXECUTE,
                evaluator.evaluate(activeLowRisk(LocalDateTime.of(2026, 11, 29, 21, 59),
                        null)).action());
        assertEquals(AutonomyPolicyAction.DEFER,
                evaluator.evaluate(activeLowRisk(LocalDateTime.of(2026, 11, 29, 22, 0),
                        null)).action(), "22:00 为开始边界（含）");
    }

    @Test
    @DisplayName("DND 普通窗口 09:00–17:00：12:00 延后到 17:00；08:59/17:00 放行")
    void dndNormalWindow() {
        Map<String, Object> dnd = Map.of("start", "09:00", "end", "17:00");
        AutonomyPolicyDecision noon = evaluator.evaluate(activeLowRisk(NOON, dnd));
        assertEquals(AutonomyPolicyAction.DEFER, noon.action());
        assertEquals(LocalDateTime.of(2026, 11, 29, 17, 0), noon.deferUntil());

        assertEquals(AutonomyPolicyAction.EXECUTE,
                evaluator.evaluate(activeLowRisk(LocalDateTime.of(2026, 11, 29, 8, 59),
                        dnd)).action());
        assertEquals(AutonomyPolicyAction.EXECUTE,
                evaluator.evaluate(activeLowRisk(LocalDateTime.of(2026, 11, 29, 17, 0),
                        dnd)).action());
    }

    @Test
    @DisplayName("紧急事件（payload.urgent=true）绕过 DND")
    void urgentBypassesDnd() {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("risk", "low");
        payload.put("urgent", true);
        AutonomyPolicyInput input = input(LocalDateTime.of(2026, 11, 29, 23, 0),
                "urgent_alert", payload, GOAL_ID, "active", "L2", null, null,
                true, "L2", null, null, 0, 0, 0);
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluator.evaluate(input).action());

        Map<String, Object> stringUrgent = new LinkedHashMap<>();
        stringUrgent.put("risk", "low");
        stringUrgent.put("urgent", "TRUE");
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluator.evaluate(input(
                LocalDateTime.of(2026, 11, 29, 23, 0), "urgent_alert", stringUrgent,
                GOAL_ID, "active", "L2", null, null, true, "L2", null, null,
                0, 0, 0)).action());
    }

    @Test
    @DisplayName("DND 配置非法回退默认 22:00–08:00；start==end 视为不启用")
    void dndInvalidOrDisabled() {
        LocalDateTime night = LocalDateTime.of(2026, 11, 29, 23, 0);
        AutonomyPolicyDecision invalid = evaluator.evaluate(activeLowRisk(night,
                Map.of("start", "25:99", "end", "x")));
        assertEquals(AutonomyPolicyAction.DEFER, invalid.action());
        assertEquals("dnd", invalid.reasonCode());
        assertEquals(LocalDateTime.of(2026, 11, 30, 8, 0), invalid.deferUntil());

        assertEquals(AutonomyPolicyAction.EXECUTE, evaluator.evaluate(activeLowRisk(night,
                Map.of("start", "22:00", "end", "22:00"))).action());
    }

    // ==================================================================
    // 等级 / 风险 / 状态 / 过期
    // ==================================================================

    @Test
    @DisplayName("等级：L0 DROP；L1 提案；L2 低风险执行/其余提案；L3 中低执行/高提案")
    void autonomyLevelAndRisk() {
        assertEquals("autonomy_level_blocked", evaluate("L0", "L2", "low").reasonCode());
        assertEquals(AutonomyPolicyAction.PROPOSE, evaluate("L1", "L1", "low").action());
        assertEquals("level_l1_requires_approval",
                evaluate("L1", "L1", "low").reasonCode());
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluate("L2", "L2", "low").action());
        assertEquals("low_risk_auto", evaluate("L2", "L2", "low").reasonCode());
        assertEquals(AutonomyPolicyAction.PROPOSE, evaluate("L2", "L2", "high").action());
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluate("L3", "L3", "medium").action());
        assertEquals("l3_medium_risk_auto", evaluate("L3", "L3", "medium").reasonCode());
        assertEquals(AutonomyPolicyAction.PROPOSE, evaluate("L3", "L3", "high").action());
    }

    @Test
    @DisplayName("等级取目标与策略更严格者；缺省风险按 high 处理")
    void effectiveLevelIsStricterAndRiskDefaultsHigh() {
        // 目标 L3 + 策略 L1 → L1（提案）
        assertEquals(AutonomyPolicyAction.PROPOSE, evaluate("L3", "L1", "low").action());
        // 目标 L1 + 策略 L3 → L1（提案）
        assertEquals(AutonomyPolicyAction.PROPOSE, evaluate("L1", "L3", "low").action());
        // 目标 L2 + 策略 L3 → L2（低风险执行）
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluate("L2", "L3", "low").action());
        // 无 risk 字段 → high → 提案
        AutonomyPolicyDecision decision = evaluator.evaluate(input(NOON, "memory_due",
                Map.of(), GOAL_ID, "active", "L2", null, null, true, "L2", null,
                noDnd(), 0, 0, 0));
        assertEquals(AutonomyPolicyAction.PROPOSE, decision.action());
        assertEquals("high", decision.risk());
        // 非法等级 → DROP
        assertEquals("autonomy_level_invalid", evaluate("L9", "L2", "low").reasonCode());
    }

    @Test
    @DisplayName("目标状态/归属/过期与事件过期：越界一律 DROP")
    void goalStateAndExpiry() {
        assertEquals("no_goal", evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), null, null, null, null, null, true, "L2",
                null, noDnd(), 0, 0, 0)).reasonCode());
        assertEquals("goal_not_found", evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, null, null, null, null, true, "L2",
                null, noDnd(), 0, 0, 0)).reasonCode());
        assertEquals("goal_not_active", evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "paused", "L2", null, null,
                true, "L2", null, noDnd(), 0, 0, 0)).reasonCode());
        assertEquals("goal_expired", evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, NOON,
                true, "L2", null, noDnd(), 0, 0, 0)).reasonCode());

        Map<String, Object> expiredPayload = Map.of("risk", "low",
                "expires_at", NOON.minusMinutes(1).toString());
        AutonomyPolicyDecision expired = evaluator.evaluate(input(NOON, "memory_due",
                expiredPayload, GOAL_ID, "active", "L2", null, null,
                true, "L2", null, noDnd(), 0, 0, 0));
        assertEquals("event_expired", expired.reasonCode());

        Map<String, Object> futurePayload = Map.of("risk", "low",
                "expires_at", NOON.plusMinutes(1).toString());
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluator.evaluate(input(NOON,
                "memory_due", futurePayload, GOAL_ID, "active", "L2", null, null,
                true, "L2", null, noDnd(), 0, 0, 0)).action());

        assertEquals("policy_disabled", evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, null,
                false, "L2", null, noDnd(), 0, 0, 0)).reasonCode());
    }

    @Test
    @DisplayName("offset 时间按系统时区归一，不能直接丢弃偏移量")
    void offsetDateTimeUsesSystemZone() {
        OffsetDateTime utc = OffsetDateTime.of(2026, 11, 29, 7, 0, 0, 0, ZoneOffset.UTC);
        LocalDateTime expected = utc.atZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime();
        assertEquals(expected, AutonomyPolicyEvaluator.parseDateTime(utc.toString()));
    }

    @Test
    @DisplayName("频率：max_per_hour/max_per_day 达上限 DEFER，未达上限放行")
    void frequencyLimits() {
        Map<String, Object> hourly = Map.of("start", "00:00", "end", "00:00",
                "max_per_hour", 3);
        AutonomyPolicyDecision atLimit = evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, null,
                true, "L2", null, hourly, 3, 0, 0));
        assertEquals(AutonomyPolicyAction.DEFER, atLimit.action());
        assertEquals("frequency_hourly", atLimit.reasonCode());
        assertEquals(NOON.plusHours(1), atLimit.deferUntil());

        assertEquals(AutonomyPolicyAction.EXECUTE, evaluator.evaluate(input(NOON,
                "memory_due", Map.of("risk", "low"), GOAL_ID, "active", "L2", null,
                null, true, "L2", null, hourly, 2, 0, 0)).action());

        Map<String, Object> daily = Map.of("start", "00:00", "end", "00:00",
                "max_per_day", 5);
        AutonomyPolicyDecision dayLimit = evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, null,
                true, "L2", null, daily, 0, 5, 0));
        assertEquals("frequency_daily", dayLimit.reasonCode());
        assertEquals(LocalDateTime.of(2026, 11, 30, 0, 0), dayLimit.deferUntil());
    }

    @Test
    @DisplayName("预算：并发不足/零预算 DEFER；目标预算优先于策略预算")
    void budgetAndConcurrency() {
        AutonomyPolicyDecision concurrency = evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, null,
                true, "L2", Map.of("concurrency", 1), noDnd(), 0, 0, 1));
        assertEquals("budget_concurrency", concurrency.reasonCode());
        assertEquals(NOON.plusMinutes(5), concurrency.deferUntil());

        AutonomyPolicyDecision exhausted = evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, null,
                true, "L2", Map.of("tokens", 0), noDnd(), 0, 0, 0));
        assertEquals("budget_exhausted", exhausted.reasonCode());

        // 目标预算 {"tokens":0} 覆盖策略 {"tokens":100}
        AutonomyPolicyDecision goalWins = evaluator.evaluate(input(NOON, "memory_due",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", Map.of("tokens", 0),
                null, true, "L2", Map.of("tokens", 100), noDnd(), 0, 0, 0));
        assertEquals("budget_exhausted", goalWins.reasonCode());

        // 目标预算 {"tokens":100} 覆盖策略 {"tokens":0}
        assertEquals(AutonomyPolicyAction.EXECUTE, evaluator.evaluate(input(NOON,
                "memory_due", Map.of("risk", "low"), GOAL_ID, "active", "L2",
                Map.of("tokens", 100), null, true, "L2", Map.of("tokens", 0),
                noDnd(), 0, 0, 0)).action());
    }

    @Test
    @DisplayName("proposal 事件防御性 DROP；非 DEFER 动作 deferUntil 为 null")
    void proposalAndDecisionShape() {
        AutonomyPolicyDecision proposal = evaluator.evaluate(input(NOON, "proposal",
                Map.of("risk", "low"), GOAL_ID, "active", "L2", null, null,
                true, "L2", null, noDnd(), 0, 0, 0));
        assertEquals(AutonomyPolicyAction.DROP, proposal.action());
        assertEquals("proposal_event", proposal.reasonCode());

        assertNull(evaluate("L2", "L2", "low").deferUntil());
        assertNotNull(evaluator.evaluate(input(NOON, "memory_due", Map.of("risk", "low"),
                GOAL_ID, "active", "L2", null, null, true, "L2", null,
                Map.of("start", "09:00", "end", "17:00"), 0, 0, 0)).deferUntil());
        assertTrue(evaluate("L2", "L2", "low").deferUntil() == null);
    }

    // ==================================================================
    // 构造辅助
    // ==================================================================

    private static Map<String, Object> noDnd() {
        return Map.of("start", "00:00", "end", "00:00");
    }

    private static AutonomyPolicyInput activeLowRisk(LocalDateTime now,
                                                     Map<String, Object> dnd) {
        return input(now, "memory_due", Map.of("risk", "low"), GOAL_ID, "active",
                "L2", null, null, true, "L2", null, dnd, 0, 0, 0);
    }

    /** 目标等级 x / 策略等级 y，其余全部放行（无 DND、无预算）。 */
    private AutonomyPolicyDecision evaluate(String goalLevel, String policyLevel,
                                            String risk) {
        return evaluator.evaluate(input(NOON, "memory_due", Map.of("risk", risk),
                GOAL_ID, "active", goalLevel, null, null, true, policyLevel, null,
                noDnd(), 0, 0, 0));
    }

    private static AutonomyPolicyInput input(LocalDateTime now, String eventType,
                                             Map<String, Object> payload, Long goalId,
                                             String goalStatus, String goalLevel,
                                             Map<String, Object> goalBudget,
                                             LocalDateTime goalExpiresAt,
                                             boolean policyEnabled, String policyLevel,
                                             Map<String, Object> policyBudget,
                                             Map<String, Object> dnd,
                                             long processedLastHour, long processedLastDay,
                                             long inFlight) {
        AutonomyPolicyInput.GoalSnapshot goal = goalStatus == null ? null
                : new AutonomyPolicyInput.GoalSnapshot(goalId, goalStatus, goalLevel,
                goalBudget, goalExpiresAt);
        return new AutonomyPolicyInput(now,
                new AutonomyPolicyInput.EventSnapshot(goalId, eventType, payload),
                goal,
                new AutonomyPolicyInput.PolicySnapshot(policyEnabled, policyLevel,
                        policyBudget, dnd),
                new AutonomyPolicyInput.UsageSnapshot(processedLastHour, processedLastDay,
                        inFlight));
    }
}