package com.verbot.harness.metrics;

import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.mapper.HarnessJobMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * 按 state 的 Job 数量 gauge 刷新（H2-02）。
 *
 * <p><b>为什么不直接在 scrape 时查库</b>：Prometheus 抓取频率由外部决定，把一条
 * {@code GROUP BY state} 挂在 Gauge 的 supplier 上等于让抓取频率驱动 DB 负载。
 * 这里改成固定 15s 的进程内快照：代价可控，最坏滞后 15s，对「队列积压/unknown 堆积」
 * 这类分钟级告警足够。</p>
 *
 * <p>只在 {@code verbot.harness.jobs.enabled=true} 时注册（与 Job 控制面同一总开关）；
 * 关闭时 gauge 保持 0，不会因查不到数据而报错。</p>
 */
@Component
@ConditionalOnProperty(name = "verbot.harness.jobs.enabled", havingValue = "true")
public class HarnessJobMetricsPoller {

    private static final Logger log = LoggerFactory.getLogger(HarnessJobMetricsPoller.class);

    private final HarnessJobMapper mapper;

    private final HarnessMetrics metrics;

    private final HarnessProperties properties;

    public HarnessJobMetricsPoller(HarnessJobMapper mapper, HarnessMetrics metrics,
                                   HarnessProperties properties) {
        this.mapper = mapper;
        this.metrics = metrics;
        this.properties = properties;
    }

    /** 固定延迟刷新；单轮失败只 WARN，下一轮自然重试（不打断调度线程）。 */
    @Scheduled(fixedDelayString = "${verbot.harness.metrics.state-poll-interval-ms:15000}",
            initialDelayString = "${verbot.harness.metrics.state-poll-interval-ms:15000}")
    public void refresh() {
        if (!properties.getJobs().isEnabled()) {
            return;
        }
        try {
            metrics.updateStateCounts(readCounts());
        } catch (RuntimeException e) {
            log.warn("harness Job 状态指标刷新失败（下一轮重试）：{}", e.getClass().getSimpleName());
        }
    }

    /** {@code GROUP BY state} → {state: count}；列名大小写不敏感（驱动/别名差异兜底）。 */
    Map<String, Long> readCounts() {
        Map<String, Long> counts = new LinkedHashMap<>();
        List<Map<String, Object>> rows = mapper.countByState();
        if (rows == null) {
            return counts;
        }
        for (Map<String, Object> row : rows) {
            if (row == null) {
                continue;
            }
            Object state = valueIgnoreCase(row, "state");
            Object count = valueIgnoreCase(row, "cnt");
            if (state == null || !(count instanceof Number number)) {
                continue;
            }
            counts.put(String.valueOf(state), number.longValue());
        }
        return counts;
    }

    private static Object valueIgnoreCase(Map<String, Object> row, String key) {
        if (row.containsKey(key)) {
            return row.get(key);
        }
        for (Map.Entry<String, Object> entry : row.entrySet()) {
            if (entry.getKey() != null && entry.getKey().equalsIgnoreCase(key)) {
                return entry.getValue();
            }
        }
        return null;
    }
}
