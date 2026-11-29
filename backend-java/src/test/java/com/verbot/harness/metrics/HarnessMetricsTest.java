package com.verbot.harness.metrics;

import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.service.HarnessJobState;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.Meter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.Set;
import java.util.TreeSet;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * H2-02 指标口径单测（不依赖 Spring/DB）。
 *
 * <p>冻结三件事：指标名存在、标签枚举固定（基数受控）、计数随业务动作变化。</p>
 */
class HarnessMetricsTest {

    private MeterRegistry registry;

    private HarnessMetrics metrics;

    private HarnessProperties properties;

    @BeforeEach
    void setUp() {
        registry = new SimpleMeterRegistry();
        properties = new HarnessProperties();
        properties.getJobs().setHeartbeatSeconds(5);
        metrics = new HarnessMetrics(registry, properties);
    }

    private static Set<String> tagValues(MeterRegistry registry, String name, String tag) {
        Set<String> values = new TreeSet<>();
        for (Meter meter : registry.get(name).meters()) {
            String value = meter.getId().getTag(tag);
            if (value != null) {
                values.add(value);
            }
        }
        return values;
    }

    @Test
    @DisplayName("gauge：4 个需告警状态全部预注册，缺失状态按 0")
    void stateGauges_preRegistered() {
        assertEquals(4, registry.get("verbot_harness.jobs").gauges().size());
        assertEquals(new TreeSet<>(HarnessMetrics.GAUGE_STATES),
                tagValues(registry, "verbot_harness.jobs", "state"));
        for (String state : HarnessMetrics.GAUGE_STATES) {
            assertEquals(0.0, registry.get("verbot_harness.jobs").tag("state", state)
                    .gauge().value(), 1e-9);
        }
    }

    @Test
    @DisplayName("gauge：unknown 随聚合快照变化；未出现的状态回落 0")
    void stateGauges_followSnapshot() {
        metrics.updateStateCounts(java.util.Map.of(
                HarnessJobState.QUEUED, 3L, HarnessJobState.UNKNOWN, 2L));
        assertEquals(3.0, registry.get("verbot_harness.jobs").tag("state", "queued")
                .gauge().value(), 1e-9);
        assertEquals(2.0, registry.get("verbot_harness.jobs").tag("state", "unknown")
                .gauge().value(), 1e-9);
        // 快照里没有 running → 0，而不是保留上一次的值（避免告警看到幽灵积压）
        assertEquals(0.0, registry.get("verbot_harness.jobs").tag("state", "running")
                .gauge().value(), 1e-9);

        metrics.updateStateCounts(java.util.Map.of(HarnessJobState.UNKNOWN, 0L));
        assertEquals(0.0, registry.get("verbot_harness.jobs").tag("state", "unknown")
                .gauge().value(), 1e-9);
        assertEquals(0.0, registry.get("verbot_harness.jobs").tag("state", "queued")
                .gauge().value(), 1e-9);
    }

    @Test
    @DisplayName("counter：retry 深度标签固定 1..3，越界深度归并到最大标签")
    void retryCounter_depthLabelsFixed() {
        assertEquals(Set.of("1", "2", "3"),
                tagValues(registry, "verbot_harness.job.retries", "depth"));
        metrics.recordRetryCreated(1);
        metrics.recordRetryCreated(2);
        metrics.recordRetryCreated(3);
        metrics.recordRetryCreated(99);
        assertEquals(1.0, registry.get("verbot_harness.job.retries").tag("depth", "1")
                .counter().count(), 1e-9);
        assertEquals(2.0, registry.get("verbot_harness.job.retries").tag("depth", "3")
                .counter().count(), 1e-9);
        assertEquals(3, registry.get("verbot_harness.job.retries").counters().size());
    }

    @Test
    @DisplayName("counter：retry 拒绝原因只有 3 个固定值；未知原因被忽略（不新增标签）")
    void retryRejected_reasonsFixed() {
        assertEquals(new TreeSet<>(HarnessMetrics.RETRY_REJECT_REASONS),
                tagValues(registry, "verbot_harness.job.retry.rejected", "reason"));
        metrics.recordRetryRejected(HarnessMetrics.REASON_NOT_RETRYABLE);
        metrics.recordRetryRejected(HarnessMetrics.REASON_DEPTH_EXCEEDED);
        metrics.recordRetryRejected(HarnessMetrics.REASON_QUOTA);
        metrics.recordRetryRejected("some_random_reason");
        assertEquals(3, registry.get("verbot_harness.job.retry.rejected").counters().size());
        for (String reason : HarnessMetrics.RETRY_REJECT_REASONS) {
            assertEquals(1.0, registry.get("verbot_harness.job.retry.rejected")
                    .tag("reason", reason).counter().count(), 1e-9);
        }
    }

    @Test
    @DisplayName("counter：租约过期 from_state 只允许 running/cancel_requested")
    void leaseExpired_labelsFixed() {
        assertEquals(Set.of("running", "cancel_requested"),
                tagValues(registry, "verbot_harness.job.lease.expired", "from_state"));
        metrics.recordLeaseExpired(HarnessJobState.RUNNING);
        metrics.recordLeaseExpired("queued");
        assertEquals(1.0, registry.get("verbot_harness.job.lease.expired")
                .tag("from_state", "running").counter().count(), 1e-9);
        assertEquals(2, registry.get("verbot_harness.job.lease.expired").counters().size());
    }

    @Test
    @DisplayName("counter：spool 清理成功/失败各一条序列")
    void spoolCleanup_twoOutcomes() {
        assertEquals(Set.of("success", "failure"),
                tagValues(registry, "verbot_harness.job.spool.cleanup", "result"));
        metrics.recordSpoolCleanup(true);
        metrics.recordSpoolCleanup(false);
        metrics.recordSpoolCleanup(false);
        assertEquals(1.0, registry.get("verbot_harness.job.spool.cleanup")
                .tag("result", "success").counter().count(), 1e-9);
        assertEquals(2.0, registry.get("verbot_harness.job.spool.cleanup")
                .tag("result", "failure").counter().count(), 1e-9);
    }

    @Test
    @DisplayName("心跳：首跳只建基准，第二跳记偏差；终态后不再跟踪")
    void heartbeat_deviationAndForget() {
        metrics.recordHeartbeat("job-1");
        assertTrue(metrics.tracksHeartbeat("job-1"));
        assertEquals(0L, (long) registry.get("verbot_harness.job.heartbeat.interval.deviation.seconds")
                .summary().count());

        metrics.recordHeartbeat("job-1");
        assertEquals(1L, (long) registry.get("verbot_harness.job.heartbeat.interval.deviation.seconds")
                .summary().count());

        metrics.forgetJob("job-1");
        assertFalse(metrics.tracksHeartbeat("job-1"));
        // forget 后再来心跳视为新基准（不会拿旧时刻算出一个巨大偏差）
        metrics.recordHeartbeat("job-1");
        assertEquals(1L, (long) registry.get("verbot_harness.job.heartbeat.interval.deviation.seconds")
                .summary().count());
        metrics.forgetJob("job-1");
    }

    @Test
    @DisplayName("租约剩余：负值忽略，正值计数")
    void leaseRemaining_ignoresNegative() {
        metrics.recordLeaseRemaining(30);
        metrics.recordLeaseRemaining(-1);
        assertEquals(1L, (long) registry.get("verbot_harness.job.lease.remaining.seconds")
                .summary().count());
        assertEquals(30.0, registry.get("verbot_harness.job.lease.remaining.seconds")
                .summary().totalAmount(), 1e-9);
    }

    @Test
    @DisplayName("标签红线：任何 harness 指标都不带 job_id/user_id/task_id")
    void noHighCardinalityTags() {
        metrics.recordRetryCreated(1);
        metrics.recordRetryRejected(HarnessMetrics.REASON_QUOTA);
        metrics.recordLeaseExpired(HarnessJobState.RUNNING);
        metrics.recordSpoolCleanup(true);
        metrics.recordHeartbeat("job-1");
        metrics.recordHeartbeat("job-1");
        for (Meter meter : registry.getMeters()) {
            if (!meter.getId().getName().startsWith("verbot_harness")) {
                continue;
            }
            Set<String> keys = meter.getId().getTags().stream()
                    .map(io.micrometer.core.instrument.Tag::getKey)
                    .collect(java.util.stream.Collectors.toSet());
            assertFalse(keys.contains("job_id"), "指标不得带 job_id：" + meter.getId());
            assertFalse(keys.contains("user_id"), "指标不得带 user_id：" + meter.getId());
            assertFalse(keys.contains("task_id"), "指标不得带 task_id：" + meter.getId());
            assertNotNull(meter.getId().getName());
        }
    }

    @Test
    @DisplayName("counter 已注册：按名字可取到（防止改名后仪表盘静默失联）")
    void countersExistByName() {
        Counter counter = registry.get("verbot_harness.job.retries").tag("depth", "1").counter();
        assertNotNull(counter);
    }

    @Test
    @DisplayName("Prometheus 导出：verbot_harness_ 前缀、counter 带 _total、标签值原样")
    void prometheusExportNames() {
        io.micrometer.prometheusmetrics.PrometheusMeterRegistry prometheus =
                new io.micrometer.prometheusmetrics.PrometheusMeterRegistry(
                        io.micrometer.prometheusmetrics.PrometheusConfig.DEFAULT);
        HarnessMetrics promMetrics = new HarnessMetrics(prometheus, properties);
        promMetrics.updateStateCounts(java.util.Map.of(HarnessJobState.UNKNOWN, 1L));
        promMetrics.recordRetryCreated(1);
        promMetrics.recordRetryRejected(HarnessMetrics.REASON_QUOTA);
        promMetrics.recordLeaseExpired(HarnessJobState.RUNNING);
        promMetrics.recordSpoolCleanup(true);

        String text = prometheus.scrape();
        assertTrue(text.contains("verbot_harness_jobs"), "gauge 名应以 verbot_harness_ 开头");
        assertTrue(text.contains("state=\"unknown\""), "state 标签值应原样导出");
        assertTrue(text.contains("verbot_harness_job_retries_total"), "counter 应带 _total 后缀");
        assertTrue(text.contains("depth=\"1\""));
        assertTrue(text.contains("verbot_harness_job_retry_rejected_total"));
        assertTrue(text.contains("reason=\"quota\""));
        assertTrue(text.contains("verbot_harness_job_spool_cleanup_total"));
        assertTrue(text.contains("verbot_harness_job_lease_expired_total"));
        // 标签红线在导出层同样成立
        assertFalse(text.contains("job_id="), "导出文本不得出现 job_id 标签");
        assertFalse(text.contains("user_id="), "导出文本不得出现 user_id 标签");
    }
}
