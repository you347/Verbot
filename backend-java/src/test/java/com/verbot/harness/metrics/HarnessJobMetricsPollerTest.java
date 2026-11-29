package com.verbot.harness.metrics;

import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.mapper.HarnessJobMapper;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * H2-02：state 聚合 → gauge 的刷新链路（不依赖 DB）。
 *
 * <p>覆盖三件事：列名大小写归一、缺失/脏行不炸、单轮失败不影响下一轮。</p>
 */
class HarnessJobMetricsPollerTest {

    private HarnessJobMapper mapper;

    private HarnessMetrics metrics;

    private SimpleMeterRegistry registry;

    private HarnessProperties properties;

    private HarnessJobMetricsPoller poller;

    @BeforeEach
    void setUp() {
        mapper = mock(HarnessJobMapper.class);
        registry = new SimpleMeterRegistry();
        properties = new HarnessProperties();
        properties.getJobs().setEnabled(true);
        metrics = new HarnessMetrics(registry, properties);
        poller = new HarnessJobMetricsPoller(mapper, metrics, properties);
    }

    private double gauge(String state) {
        return registry.get("verbot_harness.jobs").tag("state", state).gauge().value();
    }

    @Test
    @DisplayName("聚合行：列名大小写不敏感，脏行/空行跳过")
    void readCounts_normalizesColumns() {
        Map<String, Object> upper = new LinkedHashMap<>();
        upper.put("STATE", "queued");
        upper.put("CNT", 5L);
        Map<String, Object> lower = new LinkedHashMap<>();
        lower.put("state", "unknown");
        lower.put("cnt", 2);
        Map<String, Object> broken = new LinkedHashMap<>();
        broken.put("state", "running");
        broken.put("cnt", null);

        when(mapper.countByState()).thenReturn(List.of(upper, lower, broken));

        Map<String, Long> counts = poller.readCounts();
        assertEquals(5L, counts.get("queued"));
        assertEquals(2L, counts.get("unknown"));
        assertEquals(false, counts.containsKey("running"));
    }

    @Test
    @DisplayName("refresh：把聚合结果写进 gauge（unknown 随状态变化）")
    void refresh_updatesGauges() {
        when(mapper.countByState()).thenReturn(List.of(row("unknown", 3L), row("queued", 1L)));
        poller.refresh();
        assertEquals(3.0, gauge("unknown"), 1e-9);
        assertEquals(1.0, gauge("queued"), 1e-9);
        assertEquals(0.0, gauge("running"), 1e-9);

        when(mapper.countByState()).thenReturn(List.of(row("queued", 0L)));
        poller.refresh();
        assertEquals(0.0, gauge("unknown"), 1e-9, "unknown 归零必须反映到 gauge");
    }

    @Test
    @DisplayName("refresh：DB 异常只吞掉本轮，不向外抛（调度线程不能被打断）")
    void refresh_swallowsFailure() {
        when(mapper.countByState()).thenThrow(new IllegalStateException("db down"));
        poller.refresh();
        assertEquals(0.0, gauge("queued"), 1e-9);
    }

    @Test
    @DisplayName("refresh：总开关关闭时不查库")
    void refresh_skipsWhenDisabled() {
        properties.getJobs().setEnabled(false);
        poller.refresh();
        assertTrue(registry.get("verbot_harness.jobs").gauges().size() == 4);
    }

    private static Map<String, Object> row(String state, long count) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("state", state);
        row.put("cnt", count);
        return row;
    }
}
