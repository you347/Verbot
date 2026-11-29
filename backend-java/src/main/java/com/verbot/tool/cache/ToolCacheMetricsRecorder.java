package com.verbot.tool.cache;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;

import org.springframework.stereotype.Component;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 工具结果缓存命中指标（H4-01，接入 H2-02 的 registry）。
 *
 * <p>指标：{@code verbot_tool_cache_lookups} counter，标签 {@code result} 固定三值
 * {@code hit / miss / bypass}。Python 侧只上报**增量**（每次 drain 后清零），
 * Java 只做累加，不做去重/回滚——指标丢一批不影响正确性。</p>
 *
 * <p><b>基数红线</b>：标签不含 {@code tool} / {@code user_id} / {@code agent_id}，
 * 否则按工具 × 租户爆炸。</p>
 */
@Component
public class ToolCacheMetricsRecorder {

    public static final String METRIC_NAME = "verbot_tool_cache.lookups";

    public static final String RESULT_HIT = "hit";

    public static final String RESULT_MISS = "miss";

    public static final String RESULT_BYPASS = "bypass";

    private static final java.util.List<String> RESULTS =
            java.util.List.of(RESULT_HIT, RESULT_MISS, RESULT_BYPASS);

    private final Map<String, Counter> counters = new LinkedHashMap<>();

    public ToolCacheMetricsRecorder(MeterRegistry registry) {
        for (String result : RESULTS) {
            counters.put(result, Counter.builder(METRIC_NAME)
                    .description("只读工具结果缓存查询结果（Python 侧增量上报）")
                    .tag("result", result)
                    .register(registry));
        }
    }

    /**
     * 累加一批增量；负值按 0 处理（防御性，正常由入参校验挡住）。
     */
    public void record(long hits, long misses, long bypasses) {
        increment(RESULT_HIT, hits);
        increment(RESULT_MISS, misses);
        increment(RESULT_BYPASS, bypasses);
    }

    private void increment(String result, long delta) {
        if (delta <= 0) {
            return;
        }
        counters.get(result).increment(delta);
    }

    /** 当前累计值（单测/诊断用）。 */
    public double count(String result) {
        Counter counter = counters.get(result);
        return counter == null ? 0.0 : counter.count();
    }
}
