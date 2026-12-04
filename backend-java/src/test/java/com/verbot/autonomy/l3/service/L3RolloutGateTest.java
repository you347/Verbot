package com.verbot.autonomy.l3.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.eval.AutonomyPolicyDecision;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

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
    @DisplayName("工具白名单：payload 工具必须全部命中")
    void toolAllowlist() {
        properties.getL3().setEnabled(true);
        properties.getL3().setAllowedTools(List.of("file_read", "file_search"));

        assertTrue(gate.evaluate(7L, 10L, l3Decision(), Map.of("tools", List.of("file_read"))).allowed());
        assertFalse(gate.evaluate(7L, 10L, l3Decision(), Map.of("tool", "shell_exec")).allowed());
    }
}
