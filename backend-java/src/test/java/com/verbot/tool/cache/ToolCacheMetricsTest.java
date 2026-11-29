package com.verbot.tool.cache;

import io.micrometer.core.instrument.Meter;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.Set;
import java.util.TreeSet;

import static org.junit.jupiter.api.Assertions.assertEquals;

/**
 * H4-01：缓存指标口径（标签固定三值、增量累加、负值忽略）。
 */
class ToolCacheMetricsTest {

    private SimpleMeterRegistry registry;

    private ToolCacheMetricsRecorder recorder;

    @BeforeEach
    void setUp() {
        registry = new SimpleMeterRegistry();
        recorder = new ToolCacheMetricsRecorder(registry);
    }

    private static Set<String> results(SimpleMeterRegistry registry) {
        Set<String> values = new TreeSet<>();
        for (Meter meter : registry.get(ToolCacheMetricsRecorder.METRIC_NAME).meters()) {
            values.add(meter.getId().getTag("result"));
        }
        return values;
    }

    @Test
    @DisplayName("标签固定 hit/miss/bypass 三条序列（不得按工具/租户打标签）")
    void labelsAreFixed() {
        assertEquals(Set.of("hit", "miss", "bypass"), results(registry));
        for (Meter meter : registry.get(ToolCacheMetricsRecorder.METRIC_NAME).meters()) {
            Set<String> keys = new TreeSet<>();
            meter.getId().getTags().forEach(tag -> keys.add(tag.getKey()));
            assertEquals(Set.of("result"), keys, "只允许 result 一个标签：" + meter.getId());
        }
    }

    @Test
    @DisplayName("增量累加：多次上报相加，不覆盖")
    void incrementsAccumulate() {
        recorder.record(2, 3, 1);
        recorder.record(1, 0, 4);
        assertEquals(3.0, recorder.count(ToolCacheMetricsRecorder.RESULT_HIT), 1e-9);
        assertEquals(3.0, recorder.count(ToolCacheMetricsRecorder.RESULT_MISS), 1e-9);
        assertEquals(5.0, recorder.count(ToolCacheMetricsRecorder.RESULT_BYPASS), 1e-9);
    }

    @Test
    @DisplayName("负值/零值忽略：不会把计数器打回负数")
    void negativeDeltasIgnored() {
        recorder.record(1, 1, 1);
        recorder.record(-5, 0, -3);
        assertEquals(1.0, recorder.count(ToolCacheMetricsRecorder.RESULT_HIT), 1e-9);
        assertEquals(1.0, recorder.count(ToolCacheMetricsRecorder.RESULT_MISS), 1e-9);
        assertEquals(1.0, recorder.count(ToolCacheMetricsRecorder.RESULT_BYPASS), 1e-9);
    }
}
