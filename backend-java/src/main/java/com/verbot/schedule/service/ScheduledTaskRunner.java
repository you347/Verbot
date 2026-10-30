package com.verbot.schedule.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * 定时任务扫描器。
 *
 * <p>固定延迟（不是固定频率）跑：上一次派发慢的时候不会叠加下一次，
 * 避免积压时把线程池占满。间隔可用 {@code verbot.schedule.poll-interval-ms} 覆盖。</p>
 *
 * <p><b>多实例安全</b>：不依赖「只部署一套」。{@code ScheduleServiceImpl#dispatchDue()}
 * 对每条到期记录先做一次 CAS 认领（{@code UPDATE ... WHERE id=? AND next_run_at=<旧值>}），
 * 影响行数为 1 才继续派发，其余实例拿到 0 直接跳过，因此多实例同时扫描也不会重复派发。
 * 这里不需要额外加锁，也不需要在扫描前做 {@code SELECT ... FOR UPDATE}。</p>
 */
@Component
public class ScheduledTaskRunner {

    private static final Logger log = LoggerFactory.getLogger(ScheduledTaskRunner.class);

    private final ScheduleService scheduleService;

    public ScheduledTaskRunner(ScheduleService scheduleService) {
        this.scheduleService = scheduleService;
    }

    @Scheduled(fixedDelayString = "${verbot.schedule.poll-interval-ms:60000}",
            initialDelayString = "${verbot.schedule.initial-delay-ms:20000}")
    public void poll() {
        try {
            int count = scheduleService.dispatchDue();
            if (count > 0) {
                log.info("定时任务扫描：本轮派发 {} 个", count);
            }
        } catch (RuntimeException e) {
            // 扫描本身异常不能让调度线程死掉
            log.error("定时任务扫描失败", e);
        }
    }
}
