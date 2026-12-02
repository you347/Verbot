package com.verbot.autonomy.goal.config;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.bind.Bindable;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.mock.env.MockEnvironment;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@code verbot.autonomy.*} 配置绑定测试（K-J1）：默认关闭 + 规划 §5 默认值 + 覆盖生效。
 *
 * <p>不启动 Spring 容器；直接使用 Boot {@link Binder}，防止 YAML/属性类键名漂移。</p>
 */
class AutonomyGoalPropertiesTest {

    private static final Bindable<AutonomyProperties> BINDABLE =
            Bindable.of(AutonomyProperties.class);

    @Test
    @DisplayName("默认值：enabled/scheduler/evaluator 关闭；上限 5、claim 20、lease 60、max-attempts 3、DND 22:00–08:00")
    void defaults() {
        AutonomyProperties props = Binder.get(new MockEnvironment())
                .bind("verbot.autonomy", BINDABLE).orElseGet(AutonomyProperties::new);

        assertFalse(props.isEnabled());
        assertFalse(props.getScheduler().isEnabled());
        assertEquals(5, props.getGoals().getMaxActivePerUser());
        assertEquals(20, props.getInbox().getClaimLimit());
        assertEquals(60, props.getInbox().getLeaseSeconds());
        assertEquals(3, props.getOutbox().getMaxAttempts());
        assertTrue(props.getOutbox().getChannelMaxAttempts().isEmpty(),
                "未配置渠道覆盖时为空，全部回退全局 max-attempts");
        assertEquals(3, props.getOutbox().maxAttemptsFor("ws"));
        assertEquals(30L, props.getOutbox().getRetryBaseSeconds());
        assertEquals(3600L, props.getOutbox().getRetryMaxSeconds());
        assertEquals(5, props.getResume().getGraceMinutes());
        assertEquals("22:00", props.getDnd().getStart());
        assertEquals("08:00", props.getDnd().getEnd());
        assertFalse(props.getGoal().getAchievedEvaluator().isEnabled(),
                "P2-01 evaluator 默认关闭");
        assertEquals(1, props.getGoal().getAchievedEvaluator().getMinReportChars());
        assertEquals(120, props.getGoal().getAchievedEvaluator().getMaxRunAgeMinutes());
    }

    @Test
    @DisplayName("覆盖：开关/上限/租约/重试/DND 全部按 key 绑定")
    void overrides() {
        MockEnvironment env = new MockEnvironment()
                .withProperty("verbot.autonomy.enabled", "true")
                .withProperty("verbot.autonomy.scheduler.enabled", "true")
                .withProperty("verbot.autonomy.goals.max-active-per-user", "9")
                .withProperty("verbot.autonomy.inbox.claim-limit", "5")
                .withProperty("verbot.autonomy.inbox.lease-seconds", "30")
                .withProperty("verbot.autonomy.outbox.max-attempts", "7")
                .withProperty("verbot.autonomy.outbox.channel-max-attempts.daymind", "5")
                .withProperty("verbot.autonomy.outbox.channel-max-attempts.ws", "2")
                .withProperty("verbot.autonomy.outbox.retry-base-seconds", "5")
                .withProperty("verbot.autonomy.outbox.retry-max-seconds", "60")
                .withProperty("verbot.autonomy.resume.grace-minutes", "9")
                .withProperty("verbot.autonomy.dnd.start", "23:30")
                .withProperty("verbot.autonomy.dnd.end", "07:15")
                .withProperty("verbot.autonomy.goal.achieved-evaluator.enabled", "true")
                .withProperty("verbot.autonomy.goal.achieved-evaluator.min-report-chars", "8")
                .withProperty("verbot.autonomy.goal.achieved-evaluator.max-run-age-minutes", "45");

        AutonomyProperties props = Binder.get(env)
                .bind("verbot.autonomy", BINDABLE)
                .orElseThrow(() -> new IllegalStateException("verbot.autonomy 未绑定"));

        assertTrue(props.isEnabled());
        assertTrue(props.getScheduler().isEnabled());
        assertEquals(9, props.getGoals().getMaxActivePerUser());
        assertEquals(5, props.getInbox().getClaimLimit());
        assertEquals(30, props.getInbox().getLeaseSeconds());
        assertEquals(7, props.getOutbox().getMaxAttempts());
        assertEquals(5, props.getOutbox().maxAttemptsFor("daymind"));
        assertEquals(2, props.getOutbox().maxAttemptsFor("WS"), "渠道名大小写不敏感");
        assertEquals(7, props.getOutbox().maxAttemptsFor("inbox"), "未列出的渠道回退全局值");
        assertEquals(5L, props.getOutbox().getRetryBaseSeconds());
        assertEquals(60L, props.getOutbox().getRetryMaxSeconds());
        assertEquals(9, props.getResume().getGraceMinutes());
        assertEquals("23:30", props.getDnd().getStart());
        assertEquals("07:15", props.getDnd().getEnd());
        assertTrue(props.getGoal().getAchievedEvaluator().isEnabled());
        assertEquals(8, props.getGoal().getAchievedEvaluator().getMinReportChars());
        assertEquals(45, props.getGoal().getAchievedEvaluator().getMaxRunAgeMinutes());
    }
}