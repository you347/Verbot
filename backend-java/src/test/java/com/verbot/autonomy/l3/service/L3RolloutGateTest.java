package com.verbot.autonomy.l3.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.eval.AutonomyPolicyDecision;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import io.micrometer.prometheusmetrics.PrometheusConfig;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import org.springframework.data.redis.core.StringRedisTemplate;

class L3RolloutGateTest {

    private AutonomyProperties properties;

    private L3RolloutGate gate;

    private static AutonomyPolicyDecision l3Decision() {
        return AutonomyPolicyDecision.execute("l3_medium_risk_auto", "L3", "medium");
    }

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        gate = new L3RolloutGate(properties);
    }

    @Test
    @DisplayName("默认关闭：L3 中风险不放行；L2 低风险不受影响")
    void disabledByDefault() {
        assertFalse(gate.evaluate(7L, 10L, l3Decision(), Map.of("tool", "file_write")).allowed());
        AutonomyPolicyDecision low = AutonomyPolicyDecision.execute("low_risk_auto", "L2", "low");
        assertTrue(gate.evaluate(7L, 10L, low, Map.of()).allowed());
    }

    @Test
    @DisplayName("用户/目标白名单命中才放行")
    void userAndGoalAllowlists() {
        properties.getL3().setEnabled(true);
        properties.getL3().setAllowedUsers(List.of(7L));
        properties.getL3().setAllowedGoals(List.of(10L));

        assertTrue(gate.evaluate(7L, 10L, l3Decision(), Map.of()).allowed());
        assertFalse(gate.evaluate(8L, 10L, l3Decision(), Map.of()).allowed());
        assertFalse(gate.evaluate(7L, 11L, l3Decision(), Map.of()).allowed());
    }

    @Test
    @DisplayName("连续启动失败达到阈值自动回滚；成功会清零计数")
    void autoRollbackAfterConsecutiveFailures() {
        properties.getL3().setEnabled(true);
        properties.getL3().setMaxConsecutiveLaunchFailures(2);

        gate.recordLaunchFailure();
        gate.recordLaunchSuccess();
        gate.recordLaunchFailure();
        assertFalse(gate.isAutoRollback(), "成功应清零连续失败");
        assertTrue(gate.evaluate(7L, 10L, l3Decision(), Map.of()).allowed());

        gate.recordLaunchFailure();
        assertTrue(gate.isAutoRollback());
        L3RolloutGate.Decision denied = gate.evaluate(7L, 10L, l3Decision(), Map.of());
        assertFalse(denied.allowed());
        org.junit.jupiter.api.Assertions.assertEquals("l3_auto_rollback", denied.reasonCode());
    }

    @Test
    @DisplayName("在线指标：allowed/blocked 计数可被 Prometheus 抓取")
    void emitsDecisionCounters() {
        properties.getL3().setEnabled(true);
        SimpleMeterRegistry registry = new SimpleMeterRegistry();
        ReflectionTestUtils.setField(gate, "meterRegistry", registry);

        gate.evaluate(7L, 10L, l3Decision(), Map.of());
        gate.evaluate(8L, 10L, l3Decision(), Map.of());
        // 默认未配置用户白名单，第二次也应允许；显式制造 blocked 用工具白名单
        properties.getL3().setAllowedTools(List.of("file_read"));
        gate.evaluate(7L, 10L, l3Decision(), Map.of("tool", "shell_exec"));

        assertTrue(registry.counter("verbot_autonomy.l3.decisions", "outcome", "allowed").count() >= 2);
        assertTrue(registry.counter("verbot_autonomy.l3.decisions", "outcome", "blocked").count() >= 1);
    }

    @Test
    @DisplayName("持久化回滚标记：Redis 有键时即使本进程未触发也拒绝 L3")
    void redisRollbackMarkerIsHonored() {
        properties.getL3().setEnabled(true);
        StringRedisTemplate redis = mock(StringRedisTemplate.class);
        when(redis.hasKey(L3RolloutGate.ROLLBACK_KEY)).thenReturn(true);
        ReflectionTestUtils.setField(gate, "redisTemplate", redis);

        L3RolloutGate.Decision denied = gate.evaluate(7L, 10L, l3Decision(), Map.of());
        assertFalse(denied.allowed());
        org.junit.jupiter.api.Assertions.assertEquals("l3_auto_rollback", denied.reasonCode());
        assertTrue(gate.isAutoRollback());
    }

    @Test
    @DisplayName("Prometheus 导出名与告警规则一致")
    void prometheusMetricNames() {
        properties.getL3().setEnabled(true);
        properties.getL3().setMaxConsecutiveLaunchFailures(1);
        PrometheusMeterRegistry registry = new PrometheusMeterRegistry(PrometheusConfig.DEFAULT);
        ReflectionTestUtils.setField(gate, "meterRegistry", registry);

        gate.evaluate(7L, 10L, l3Decision(), Map.of());
        gate.recordLaunchFailure();
        String scrape = registry.scrape();
        assertTrue(scrape.contains("verbot_autonomy_l3_decisions_total"));
        assertTrue(scrape.contains("verbot_autonomy_l3_launches_total"));
        assertTrue(scrape.contains("verbot_autonomy_l3_auto_rollback_active"));
    }

    @Test
    @DisplayName("影子模式：本可放行也降级 PROPOSE，绝不返回 allowed")
    void shadowModeNeverAllowsExecution() {
        properties.getL3().setEnabled(true);
        properties.getL3().setShadow(true);

        L3RolloutGate.Decision decision = gate.evaluate(7L, 10L, l3Decision(), Map.of());
        assertFalse(decision.allowed());
        org.junit.jupiter.api.Assertions.assertEquals("l3_shadow", decision.reasonCode());
    }

    @Test
    @DisplayName("工具白名单：payload 工具必须全部命中")
    void toolAllowlist() {
        properties.getL3().setEnabled(true);
        properties.getL3().setAllowedTools(List.of("file_read", "file_search"));

        assertTrue(gate.evaluate(7L, 10L, l3Decision(), Map.of("tools", List.of("file_read"))).allowed());
        assertFalse(gate.evaluate(7L, 10L, l3Decision(), Map.of("tool", "shell_exec")).allowed());
    }
}
