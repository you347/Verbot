package com.verbot.harness.service;

import com.verbot.harness.config.HarnessProperties;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * spool 到期清理调度（H3B-J）。
 *
 * <p>只在 {@code verbot.harness.output.cleanup-enabled=true}（默认）时注册；关闭后
 * 既不扫描也不删除，文件与 {@code harness_jobs.spool_ref} 全部保留（回滚口径）。</p>
 *
 * <p>候选筛选与删除语义见 {@link HarnessJobService#cleanupExpiredSpools()}：仅终态 +
 * 保留期已过 + {@code spool_ref} 非空；删除失败保留 ref，下一轮自然重试。</p>
 */
@Component
@ConditionalOnProperty(name = "verbot.harness.output.cleanup-enabled",
        havingValue = "true", matchIfMissing = true)
public class HarnessJobCleanupSweeper {

    private static final Logger log = LoggerFactory.getLogger(HarnessJobCleanupSweeper.class);

    private final HarnessJobService jobService;

    private final HarnessProperties properties;

    public HarnessJobCleanupSweeper(HarnessJobService jobService, HarnessProperties properties) {
        this.jobService = jobService;
        this.properties = properties;
    }

    /** 固定延迟（默认 10 分钟，同时作为首轮延迟）；单轮失败不终止调度。 */
    @Scheduled(fixedDelayString = "${verbot.harness.output.cleanup-interval-ms:600000}",
            initialDelayString = "${verbot.harness.output.cleanup-interval-ms:600000}")
    public void sweep() {
        if (!properties.getOutput().isCleanupEnabled()) {
            return;
        }
        try {
            int cleaned = jobService.cleanupExpiredSpools();
            if (cleaned > 0) {
                log.info("spool 清理本轮完成 {} 个 Job（spool_ref 已清空，行保留）", cleaned);
            }
        } catch (RuntimeException e) {
            // 调度线程不能因单轮失败而停止；下一轮会重试
            log.error("spool 到期清理失败（下一轮重试）", e);
        }
    }
}