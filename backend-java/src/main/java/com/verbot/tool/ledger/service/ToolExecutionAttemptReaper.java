package com.verbot.tool.ledger.service;

import com.verbot.tool.ledger.config.ToolLedgerProperties;
import com.verbot.tool.ledger.mapper.ToolExecutionAttemptMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * attempt TTL 清理（H2-01）。
 *
 * <p><b>删什么</b>：只删 <b>终态</b>（{@code succeeded/failed/unknown}）且
 * {@code finished_at} 早于「库时钟 - 保留期」的 {@code tool_execution_attempts} 行。
 * {@code running} 是唯一活跃态，谓词里根本不出现，因此活跃执行永远删不到。</p>
 *
 * <p><b>不删什么</b>：{@code tool_executions} 主表一行都不动 —— 主表是一次逻辑调用的
 * 真源（幂等键、策略快照、attempt_count），删它会破坏幂等与审计；本清理只回收
 * 「每次尝试」这类可再生的过程行。</p>
 *
 * <p><b>时间口径</b>：阈值一律用<b>库时钟</b> {@code NOW(3)}，不用应用时钟。
 * 因为 {@code finished_at} 也是库侧写入的时间值，两者同源才不会出现「应用时钟快一点
 * 就提前删掉尚未过期的行」。这与 harness 租约比较（必须与心跳同源、用应用时钟）
 * 是不同问题，不要混用。</p>
 *
 * <p><b>失败口径</b>：任何异常只记 ERROR 并返回 ok=false，不向调度线程抛，
 * 下一轮自然重试；清理失败绝不影响工具主链路，也不回滚任何业务事务。</p>
 *
 * <p><b>可观测</b>：每轮记录「候选数 / 删除数 / 跳过数 / 耗时」。跳过数 = 因单轮上限
 * 没清完的剩余量；它持续大于 0 说明积压速度快于清理速度，需要调小 interval 或调大 batch。</p>
 */
@Component
@ConditionalOnProperty(name = "verbot.tool-exec-ledger.attempt-reaper-enabled",
        havingValue = "true", matchIfMissing = true)
public class ToolExecutionAttemptReaper {

    private static final Logger log = LoggerFactory.getLogger(ToolExecutionAttemptReaper.class);

    private final ToolExecutionAttemptMapper attemptMapper;

    private final ToolLedgerProperties properties;

    public ToolExecutionAttemptReaper(ToolExecutionAttemptMapper attemptMapper,
                                      ToolLedgerProperties properties) {
        this.attemptMapper = attemptMapper;
        this.properties = properties;
    }

    /** 单轮结果（只做观测，不参与业务判断）。 */
    public record ReapStats(long candidates, int deleted, long skipped, long elapsedMs, boolean ok) {
    }

    /**
     * 定时入口：默认每 30 分钟一轮（首轮延迟同 interval，避免启动抖动期抢 DB）。
     *
     * <p>间隔可用 {@code verbot.tool-exec-ledger.attempt-reaper-interval-ms} 覆盖；
     * 关闭用 {@code verbot.tool-exec-ledger.attempt-reaper-enabled=false}。</p>
     */
    @Scheduled(fixedDelayString = "${verbot.tool-exec-ledger.attempt-reaper-interval-ms:1800000}",
            initialDelayString = "${verbot.tool-exec-ledger.attempt-reaper-interval-ms:1800000}")
    public void scheduledReap() {
        reapOnce();
    }

    /**
     * 执行一轮清理（永不抛 RuntimeException，便于测试与手工触发）。
     *
     * @return 本轮统计；{@code ok=false} 表示本轮失败，行数全为 0
     */
    public ReapStats reapOnce() {
        long startedAt = System.nanoTime();
        if (!properties.isAttemptReaperEnabled()) {
            return new ReapStats(0, 0, 0, elapsedMs(startedAt), true);
        }
        int retentionHours = properties.getAttemptRetentionHours();
        int batchSize = properties.getAttemptReaperBatchSize();
        try {
            long candidates = attemptMapper.countExpiredTerminalAttempts(retentionHours);
            if (candidates <= 0) {
                return new ReapStats(0, 0, 0, elapsedMs(startedAt), true);
            }
            int deleted = attemptMapper.deleteExpiredTerminalAttempts(retentionHours, batchSize);
            long skipped = Math.max(0L, candidates - deleted);
            long elapsed = elapsedMs(startedAt);
            log.info("attempt TTL 清理完成：候选={} 删除={} 跳过={} 耗时={}ms 保留期={}h 批量上限={}",
                    candidates, deleted, skipped, elapsed, retentionHours, batchSize);
            return new ReapStats(candidates, deleted, skipped, elapsed, true);
        } catch (RuntimeException e) {
            // 只记日志：调度线程不能因单轮失败停止，业务事务也不受牵连
            log.error("attempt TTL 清理失败（下一轮重试，不影响工具主链路）：保留期={}h 批量上限={}",
                    retentionHours, batchSize, e);
            return new ReapStats(0, 0, 0, elapsedMs(startedAt), false);
        }
    }

    private static long elapsedMs(long startedAt) {
        return (System.nanoTime() - startedAt) / 1_000_000L;
    }
}
