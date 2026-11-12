package com.verbot.task.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/**
 * 运行失联看门狗（P5/V2）：把心跳超时的 {@code task_runs(running)} 收口为
 * {@code ended/restarted}，并写 {@code task_events(run_ended)}。
 *
 * <p>与 {@link TaskWatchdog} 的区别：{@code TaskWatchdog} 按 {@code tasks.status} 超时置
 * error（业务兜底）；本类只修正运行态真源 {@code task_runs}，<b>不改 {@code tasks.status}</b>
 * ——「待恢复」阶段投影留给 V6。</p>
 *
 * <p>配置（application.yml 由 V5 落盘，本卡只用默认值）：
 * {@code verbot.task.run-watchdog.enabled/stale-seconds/scan-interval-ms/initial-delay-ms}。</p>
 */
@Component
public class TaskRunWatchdog {

    private static final Logger log = LoggerFactory.getLogger(TaskRunWatchdog.class);

    private final TaskRunService taskRunService;

    @Value("${verbot.task.run-watchdog.enabled:true}")
    private boolean enabled;

    @Value("${verbot.task.run-watchdog.stale-seconds:90}")
    private int staleSeconds;

    public TaskRunWatchdog(TaskRunService taskRunService) {
        this.taskRunService = taskRunService;
    }

    @Scheduled(fixedDelayString = "${verbot.task.run-watchdog.scan-interval-ms:60000}",
            initialDelayString = "${verbot.task.run-watchdog.initial-delay-ms:45000}")
    public void sweep() {
        if (!enabled) {
            return;
        }
        int seconds = Math.max(1, staleSeconds);
        try {
            int swept = taskRunService.sweepStaleRuns(seconds);
            if (swept > 0) {
                log.info("run 失联看门狗本轮收口 {} 个 run（阈值 {}s）", swept, seconds);
            }
        } catch (RuntimeException e) {
            log.error("run 失联看门狗扫描失败", e);
        }
    }
}
