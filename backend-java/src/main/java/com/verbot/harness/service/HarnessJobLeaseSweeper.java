package com.verbot.harness.service;

import com.verbot.harness.config.HarnessProperties;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * 租约清扫调度（H3A-J · A6）：
 * {@code running/cancel_requested} 且租约过期 → {@code unknown}，清空 worker/token/租约，
 * 写 {@code job_unknown}；<b>不自动重跑</b>。
 *
 * <p>只在 {@code verbot.harness.jobs.enabled=true} 时执行（与创建 Job 同一总开关；
 * 关闭时 Job 控制面整体回滚为「显式失败」，不产生后台状态迁移）。间隔固定 15s，
 * 与规划 §3.5 的心跳 5s / 租约 30s 匹配（最长 3 个心跳周期后判定失联）。</p>
 */
@Component
@ConditionalOnProperty(name = "verbot.harness.jobs.enabled", havingValue = "true")
public class HarnessJobLeaseSweeper {

    private static final Logger log = LoggerFactory.getLogger(HarnessJobLeaseSweeper.class);

    private final HarnessJobService jobService;

    private final HarnessProperties properties;

    public HarnessJobLeaseSweeper(HarnessJobService jobService, HarnessProperties properties) {
        this.jobService = jobService;
        this.properties = properties;
    }

    @Scheduled(fixedDelay = 15000, initialDelay = 15000)
    public void sweep() {
        if (!properties.getJobs().isEnabled()) {
            return;
        }
        try {
            int swept = jobService.sweepExpiredLeases();
            if (swept > 0) {
                log.warn("租约清扫本轮置 unknown {} 个 harness job（不自动重跑）", swept);
            }
        } catch (RuntimeException e) {
            // 调度线程不能因单轮失败而停止；下一轮会重试
            log.error("租约清扫失败（下一轮重试）", e);
        }
    }
}