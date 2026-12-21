package com.verbot.learning.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.learning.dto.LearningDecayData;
import com.verbot.learning.repository.LearningMaintenanceRepository;
import com.verbot.learning.repository.LearningMaintenanceRepository.GlobalMemoryUtilityRow;
import com.verbot.learning.repository.LearningMetricsRepository;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.List;

/**
 * LA-15 效用衰减定时作业（§6.1 90 天半衰期）。
 *
 * <p>默认关闭（{@code verbot.learning.decay-enabled=false}）：关闭时零 DB/HTTP 调用。
 * 开启后按间隔执行：</p>
 * <ul>
 *   <li>共享记忆（{@code global_memories}）：Java 直接算衰减并带 version 乐观锁更新；</li>
 *   <li>私有记忆（{@code agent_memories}）：经 Python 内部端点
 *       {@code POST /api/v1/internal/learning/decay} 由 Python 直写（保持写权边界）。</li>
 * </ul>
 * <p>公式：{@code 0.5 + (u - 0.5) × 0.5^(Δdays / 90)}，夹紧 [0.05, 0.95]；
 * 以 {@code updated_at} 为上次结算时间，衰减后刷新 {@code updated_at} 避免重复衰减；
 * 不改正文、计数、置信度。失败 fail-soft 只记日志，不抛出到调度线程。</p>
 */
@Service
public class LearningDecayJob {

    private static final Logger log = LoggerFactory.getLogger(LearningDecayJob.class);

    private static final double HALF_LIFE_DAYS = 90.0;
    private static final BigDecimal MIN_UTILITY = new BigDecimal("0.050");
    private static final BigDecimal MAX_UTILITY = new BigDecimal("0.950");
    private static final BigDecimal NEUTRAL = new BigDecimal("0.500");

    private final LearningMaintenanceRepository maintenanceRepository;
    private final LearningMetricsRepository metricsRepository;
    private final PythonInternalClient pythonInternalClient;

    @Value("${verbot.learning.decay-enabled:${VERBOT_LEARNING_DECAY_ENABLED:false}}")
    private boolean decayEnabled = false;

    @Value("${verbot.learning.decay-min-days:1.0}")
    private double minDays = 1.0;

    @Value("${verbot.learning.decay-batch-size:1000}")
    private int batchSize = 1000;

    public LearningDecayJob(LearningMaintenanceRepository maintenanceRepository,
                            LearningMetricsRepository metricsRepository,
                            PythonInternalClient pythonInternalClient) {
        this.maintenanceRepository = maintenanceRepository;
        this.metricsRepository = metricsRepository;
        this.pythonInternalClient = pythonInternalClient;
    }

    public record RunResult(boolean disabled, int globalScanned, int globalUpdated, int globalSkipped,
                            int privateScanned, int privateUpdated, int privateSkipped,
                            boolean privateFailed) {
    }

    @Scheduled(fixedDelayString = "${verbot.learning.decay-scan-ms:86400000}",
            initialDelayString = "${verbot.learning.decay-initial-delay-ms:60000}")
    public void poll() {
        if (!decayEnabled) {
            return;
        }
        try {
            RunResult result = runOnce(LocalDateTime.now());
            if (result.globalUpdated() > 0 || result.privateUpdated() > 0) {
                log.info("效用衰减作业完成：global_updated={} private_updated={}",
                        result.globalUpdated(), result.privateUpdated());
            }
        } catch (RuntimeException e) {
            log.warn("效用衰减作业失败（fail-soft）：{}", e.getClass().getSimpleName());
        }
    }

    public RunResult runOnce(LocalDateTime now) {
        if (!decayEnabled) {
            return new RunResult(true, 0, 0, 0, 0, 0, 0, false);
        }
        LocalDateTime current = now == null ? LocalDateTime.now() : now;
        int globalScanned = 0;
        int globalUpdated = 0;
        int globalSkipped = 0;
        List<GlobalMemoryUtilityRow> rows;
        try {
            rows = maintenanceRepository.listGlobalDecayCandidates(Math.max(1, batchSize));
        } catch (RuntimeException e) {
            log.warn("读取共享记忆衰减候选失败：{}", e.getClass().getSimpleName());
            rows = List.of();
        }
        for (GlobalMemoryUtilityRow row : rows) {
            globalScanned++;
            if (row.updatedAt() == null) {
                globalSkipped++;
                continue;
            }
            double elapsedDays = Duration.between(row.updatedAt(), current).getSeconds() / 86400.0;
            if (elapsedDays < minDays) {
                globalSkipped++;
                continue;
            }
            BigDecimal before = row.utilityScore() == null ? NEUTRAL : row.utilityScore();
            BigDecimal after = decay(before, elapsedDays);
            if (after.compareTo(before) == 0) {
                globalSkipped++;
                continue;
            }
            try {
                int affected = maintenanceRepository.updateGlobalUtility(
                        row.id(), row.userId(), row.version(), after, current);
                if (affected > 0) {
                    globalUpdated++;
                } else {
                    globalSkipped++;
                }
            } catch (RuntimeException e) {
                globalSkipped++;
                log.warn("更新共享记忆效用失败：memory_id={} error={}",
                        row.id(), e.getClass().getSimpleName());
            }
        }

        int privateScanned = 0;
        int privateUpdated = 0;
        int privateSkipped = 0;
        boolean privateFailed = false;
        try {
            LearningDecayData data = pythonInternalClient.triggerLearningDecay(
                    minDays, Math.max(1, batchSize));
            if (data != null) {
                privateScanned = (int) data.getScanned();
                privateUpdated = (int) data.getUpdated();
                privateSkipped = (int) data.getSkipped();
            }
        } catch (RuntimeException e) {
            privateFailed = true;
            log.warn("触发私有记忆效用衰减失败（fail-soft）：{}", e.getClass().getSimpleName());
        }
        if (globalUpdated > 0 || privateUpdated > 0) {
            try {
                metricsRepository.recordSystemLog("learning",
                        "learning_utility_decay global_updated=" + globalUpdated
                                + " private_updated=" + privateUpdated);
            } catch (RuntimeException e) {
                log.warn("效用衰减审计日志写入失败：{}", e.getClass().getSimpleName());
            }
        }
        return new RunResult(false, globalScanned, globalUpdated, globalSkipped,
                privateScanned, privateUpdated, privateSkipped, privateFailed);
    }

    /** 90 天半衰期衰减（相对中性值 0.5）；夹紧 [0.05, 0.95] 并保留 3 位小数。 */
    public static BigDecimal decay(BigDecimal utility, double days) {
        BigDecimal current = utility == null ? NEUTRAL : utility;
        if (current.compareTo(MIN_UTILITY) < 0) {
            current = MIN_UTILITY;
        } else if (current.compareTo(MAX_UTILITY) > 0) {
            current = MAX_UTILITY;
        }
        double base = current.doubleValue();
        double value = 0.5 + (base - 0.5) * Math.pow(0.5, Math.max(0.0, days) / HALF_LIFE_DAYS);
        BigDecimal result = BigDecimal.valueOf(value).setScale(3, RoundingMode.HALF_UP);
        if (result.compareTo(MIN_UTILITY) < 0) {
            return MIN_UTILITY;
        }
        if (result.compareTo(MAX_UTILITY) > 0) {
            return MAX_UTILITY;
        }
        return result;
    }

    void setDecayEnabled(boolean value) {
        this.decayEnabled = value;
    }

    void setMinDays(double value) {
        this.minDays = value;
    }

    void setBatchSize(int value) {
        this.batchSize = value;
    }
}
