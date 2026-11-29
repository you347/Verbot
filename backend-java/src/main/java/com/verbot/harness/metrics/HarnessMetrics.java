package com.verbot.harness.metrics;

import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.service.HarnessJobState;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.DistributionSummary;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;

import org.springframework.stereotype.Component;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Harness Job 指标埋点（Wave B / H2-02）。
 *
 * <p><b>命名口径</b>：统一 {@code verbot_harness_} 前缀（Micrometer 内部用点号分隔，
 * Prometheus 导出时转下划线）。</p>
 *
 * <table>
 *   <caption>指标清单</caption>
 *   <tr><th>名称</th><th>类型</th><th>标签</th></tr>
 *   <tr><td>{@code verbot_harness.jobs}</td><td>gauge</td><td>state（queued/running/cancel_requested/unknown）</td></tr>
 *   <tr><td>{@code verbot_harness.job.retries}</td><td>counter</td><td>depth（1..3）</td></tr>
 *   <tr><td>{@code verbot_harness.job.retry.rejected}</td><td>counter</td><td>reason（not_retryable/depth_exceeded/quota）</td></tr>
 *   <tr><td>{@code verbot_harness.job.lease.remaining.seconds}</td><td>summary</td><td>—</td></tr>
 *   <tr><td>{@code verbot_harness.job.heartbeat.interval.deviation.seconds}</td><td>summary</td><td>—</td></tr>
 *   <tr><td>{@code verbot_harness.job.lease.expired}</td><td>counter</td><td>from_state（running/cancel_requested）</td></tr>
 *   <tr><td>{@code verbot_harness.job.spool.cleanup}</td><td>counter</td><td>result（success/failure）</td></tr>
 * </table>
 *
 * <p><b>基数红线</b>：标签值全部是**固定枚举**，不含 {@code job_id} / {@code user_id} /
 * {@code task_id} / 时间戳。心跳偏差只在进程内按 job_id 记「上一次心跳时刻」，该 map 在
 * Job 终态/清扫时移除，仅用于消除标签，**不导出** job_id。</p>
 */
@Component
public class HarnessMetrics {

    /** 状态 gauge 只覆盖需要告警的 4 个状态（终态计数对容量告警无意义，避免无谓序列）。 */
    public static final java.util.List<String> GAUGE_STATES = java.util.List.of(
            HarnessJobState.QUEUED, HarnessJobState.RUNNING,
            HarnessJobState.CANCEL_REQUESTED, HarnessJobState.UNKNOWN);

    /** 重试成功计数的深度标签（契约 retry_depth 0..3）。 */
    public static final int MAX_DEPTH_LABEL = 3;

    /** 重试拒绝原因（固定三类；其它拒绝不计入，避免标签漂移）。 */
    public static final String REASON_NOT_RETRYABLE = "not_retryable";

    public static final String REASON_DEPTH_EXCEEDED = "depth_exceeded";

    public static final String REASON_QUOTA = "quota";

    public static final java.util.List<String> RETRY_REJECT_REASONS = java.util.List.of(
            REASON_NOT_RETRYABLE, REASON_DEPTH_EXCEEDED, REASON_QUOTA);

    private final Map<String, AtomicLong> stateGauges = new LinkedHashMap<>();

    private final Map<Integer, Counter> retryCounters = new LinkedHashMap<>();

    private final Map<String, Counter> retryRejectedCounters = new LinkedHashMap<>();

    private final Map<String, Counter> leaseExpiredCounters = new LinkedHashMap<>();

    private final DistributionSummary leaseRemaining;

    private final DistributionSummary heartbeatDeviation;

    private final Counter spoolCleanupSuccess;

    private final Counter spoolCleanupFailure;

    /** 进程内「上一次心跳」时刻（毫秒）；只用于算偏差，不导出、不持久化。 */
    private final Map<String, Long> lastHeartbeatMillis = new ConcurrentHashMap<>();

    private final int expectedHeartbeatSeconds;

    public HarnessMetrics(MeterRegistry registry, HarnessProperties properties) {
        this.expectedHeartbeatSeconds = Math.max(1,
                properties.getJobs().getHeartbeatSeconds());
        for (String state : GAUGE_STATES) {
            AtomicLong value = new AtomicLong();
            stateGauges.put(state, value);
            Gauge.builder("verbot_harness.jobs", value, AtomicLong::get)
                    .description("Harness Job 数量（按 state；仅 4 个需告警的非终态）")
                    .tag("state", state)
                    .register(registry);
        }
        for (int depth = 1; depth <= MAX_DEPTH_LABEL; depth++) {
            retryCounters.put(depth, Counter.builder("verbot_harness.job.retries")
                    .description("人工重试创建成功数（按新 Job 的 retry_depth）")
                    .tag("depth", String.valueOf(depth))
                    .register(registry));
        }
        for (String reason : RETRY_REJECT_REASONS) {
            retryRejectedCounters.put(reason, Counter.builder("verbot_harness.job.retry.rejected")
                    .description("人工重试被拒绝数（按原因）")
                    .tag("reason", reason)
                    .register(registry));
        }
        for (String state : java.util.List.of(HarnessJobState.RUNNING,
                HarnessJobState.CANCEL_REQUESTED)) {
            leaseExpiredCounters.put(state, Counter.builder("verbot_harness.job.lease.expired")
                    .description("租约过期被清扫置 unknown 的数量（按清扫前状态）")
                    .tag("from_state", state)
                    .register(registry));
        }
        this.leaseRemaining = DistributionSummary.builder(
                        "verbot_harness.job.lease.remaining.seconds")
                .description("claim/心跳时租约剩余秒数（约等于 lease-seconds）")
                .baseUnit("seconds")
                .register(registry);
        this.heartbeatDeviation = DistributionSummary.builder(
                        "verbot_harness.job.heartbeat.interval.deviation.seconds")
                .description("相邻心跳间隔与配置心跳间隔的偏差绝对值（秒）")
                .baseUnit("seconds")
                .register(registry);
        this.spoolCleanupSuccess = Counter.builder("verbot_harness.job.spool.cleanup")
                .description("spool 到期清理结果")
                .tag("result", "success")
                .register(registry);
        this.spoolCleanupFailure = Counter.builder("verbot_harness.job.spool.cleanup")
                .description("spool 到期清理结果")
                .tag("result", "failure")
                .register(registry);
    }

    /**
     * 用一次 {@code GROUP BY state} 的快照更新 gauge；缺失状态按 0 处理。
     *
     * <p>只在轮询线程调用（见 {@link HarnessJobMetricsPoller}）。</p>
     */
    public void updateStateCounts(Map<String, Long> counts) {
        for (Map.Entry<String, AtomicLong> entry : stateGauges.entrySet()) {
            Long count = counts == null ? null : counts.get(entry.getKey());
            entry.getValue().set(count == null ? 0L : Math.max(0L, count));
        }
    }

    /** 人工重试成功创建一条新 Job（depth 越界按最大标签兜底，仍不产生新标签）。 */
    public void recordRetryCreated(Integer depth) {
        int normalized = depth == null ? 1 : depth;
        if (normalized < 1) {
            normalized = 1;
        }
        if (normalized > MAX_DEPTH_LABEL) {
            normalized = MAX_DEPTH_LABEL;
        }
        retryCounters.get(normalized).increment();
    }

    /** 人工重试被拒绝；reason 必须在固定枚举内（未知原因直接忽略，防止标签爆炸）。 */
    public void recordRetryRejected(String reason) {
        Counter counter = retryRejectedCounters.get(reason);
        if (counter != null) {
            counter.increment();
        }
    }

    /** claim/心跳成功后记录租约剩余（秒）；非法值忽略。 */
    public void recordLeaseRemaining(long seconds) {
        if (seconds >= 0) {
            leaseRemaining.record(seconds);
        }
    }

    /**
     * 心跳到达：与同 Job 上一次心跳（或 claim 时刻）比较，记录与配置间隔的偏差。
     *
     * <p>第一次心跳没有基准，只登记时刻不记偏差。</p>
     */
    public void recordHeartbeat(String jobId) {
        if (jobId == null || jobId.isBlank()) {
            return;
        }
        long now = System.currentTimeMillis();
        Long previous = lastHeartbeatMillis.put(jobId, now);
        if (previous == null) {
            return;
        }
        double deviation = Math.abs((now - previous) / 1000.0 - expectedHeartbeatSeconds);
        heartbeatDeviation.record(deviation);
    }

    /** Job 进入终态/被清扫：移除进程内心跳基准，避免长期运行后 map 无界增长。 */
    public void forgetJob(String jobId) {
        if (jobId != null) {
            lastHeartbeatMillis.remove(jobId);
        }
    }

    /** 租约过期清扫；from_state 只接受 running/cancel_requested。 */
    public void recordLeaseExpired(String fromState) {
        Counter counter = leaseExpiredCounters.get(fromState);
        if (counter != null) {
            counter.increment();
        }
    }

    /** spool 到期清理：success=已删除文件并清空 spool_ref；failure=删除失败/异常（保留 ref）。 */
    public void recordSpoolCleanup(boolean success) {
        (success ? spoolCleanupSuccess : spoolCleanupFailure).increment();
    }

    /** 进程内是否还有心跳基准（测试/诊断用，不参与指标导出）。 */
    boolean tracksHeartbeat(String jobId) {
        return lastHeartbeatMillis.containsKey(jobId);
    }
}
