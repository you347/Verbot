package com.verbot.autonomy.l3.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

class L3OnlineEvaluatorTest {

    private JdbcTemplate jdbc;
    private AutonomyProperties properties;
    private L3RolloutGate gate;
    private L3OnlineEvaluator evaluator;

    @BeforeEach
    void setUp() {
        jdbc = mock(JdbcTemplate.class);
        properties = new AutonomyProperties();
        properties.setEnabled(true);
        properties.getL3().setEnabled(true);
        properties.getL3().getOnlineEval().setMinSamples(2);
        gate = new L3RolloutGate(properties);
        evaluator = new L3OnlineEvaluator(jdbc, properties, gate);
    }

    private void stats(long total, long success, double seconds, double tokens) {
        when(jdbc.queryForMap(anyString(), any()))
                .thenReturn(Map.of("total", total, "success", success,
                        "avg_seconds", seconds, "avg_tokens", tokens));
    }

    @Test
    @DisplayName("样本不足不动作")
    void insufficientSamplesNoop() {
        stats(1, 0, 9999, 999999);
        assertFalse(evaluator.runOnce());
        assertFalse(gate.isAutoRollback());
    }

    @Test
    @DisplayName("质量失败率越界 → 自动回滚")
    void failureRateTriggersRollback() {
        stats(4, 1, 10, 1000);
        assertTrue(evaluator.runOnce());
        assertTrue(gate.isAutoRollback());
    }

    @Test
    @DisplayName("时延/成本越界 → 自动回滚")
    void latencyAndCostTriggerRollback() {
        stats(2, 2, 9999, 1000);
        assertTrue(evaluator.runOnce());
        assertTrue(gate.isAutoRollback());

        L3RolloutGate another = new L3RolloutGate(properties);
        L3OnlineEvaluator costEvaluator = new L3OnlineEvaluator(jdbc, properties, another);
        stats(2, 2, 10, 999999);
        assertTrue(costEvaluator.runOnce());
        assertTrue(another.isAutoRollback());
    }
}
