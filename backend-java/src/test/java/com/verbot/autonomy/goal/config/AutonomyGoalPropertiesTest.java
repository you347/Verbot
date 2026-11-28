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
    @DisplayName("默认值：enabled/scheduler 关闭；上限 5、claim 20、lease 60、max-attempts 3、DND 22:00–08:00")
    void defaults() {
        AutonomyProperties props = Binder.get(new MockEnvironment())
                .bind("verbot.autonomy", BINDABLE).orElseGet(AutonomyProperties::new);

        assertFalse(props.isEnabled());
        assertFalse(props.getScheduler().isEnabled());
        assertEquals(5, props.getGoals().getMaxActivePerUser());
        assertEquals(20, props.getInbox().getClaimLimit());
        assertEquals(60, props.getInbox().getLeaseSeconds());
        assertEquals(3, props.getOutbox().getMaxAttempts());
        assertEquals("22:00", props.getDnd().getStart());
        assertEquals("08:00", props.getDnd().getEnd());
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
                .withProperty("verbot.autonomy.dnd.start", "23:30")
                .withProperty("verbot.autonomy.dnd.end", "07:15");

        AutonomyProperties props = Binder.get(env)
                .bind("verbot.autonomy", BINDABLE)
                .orElseThrow(() -> new IllegalStateException("verbot.autonomy 未绑定"));

        assertTrue(props.isEnabled());
        assertTrue(props.getScheduler().isEnabled());
        assertEquals(9, props.getGoals().getMaxActivePerUser());
        assertEquals(5, props.getInbox().getClaimLimit());
        assertEquals(30, props.getInbox().getLeaseSeconds());
        assertEquals(7, props.getOutbox().getMaxAttempts());
        assertEquals("23:30", props.getDnd().getStart());
        assertEquals("07:15", props.getDnd().getEnd());
    }
}