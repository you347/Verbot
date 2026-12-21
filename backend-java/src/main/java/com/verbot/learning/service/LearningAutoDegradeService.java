package com.verbot.learning.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.learning.dto.LearningRuntimeStateData;
import com.verbot.learning.repository.LearningMetricsRepository;
import com.verbot.learning.repository.LearningMetricsRepository.DailyTaskStats;
import com.verbot.learning.repository.LearningMetricsRepository.FeedbackStats;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * LA-15 自动降级作业（§6.6）。
 *
 * <p>仅在总开关 {@code verbot.learning.auto-degrade-enabled=true} 且 Python 运行态为
 * enforce（utility 重排或混合检索任一 enforce）时评估：</p>
 * <ul>
 *   <li>{@code rework_rate}：最近 3 个连续自然日（每日任务样本 ≥ min-daily-samples）
 *       单调上升且整体升幅 &gt; {@code rework-rise-threshold}（默认 0.02）；</li>
 *   <li>{@code memory_contradiction_rate}：最近 {@code feedback-window-days} 天全系统反馈中
 *       负向/纠正信号占比 &gt; {@code contradiction-threshold}（默认 0.4，且样本 ≥ min-feedback-samples）；</li>
 * </ul>
 * <p>命中 → 写 Redis 运行时覆盖（utility/hybrid 切回 shadow）、写 {@code system_logs} 审计，
 * 并向活跃用户写入站内通知（{@code notifications}，type=system_update，只含指标数值）。
 * 已降级时幂等跳过，不重复通知；回滚由运维调用 internal reset 端点清除覆盖。</p>
 */
@Service
public class LearningAutoDegradeService {

    private static final Logger log = LoggerFactory.getLogger(LearningAutoDegradeService.class);

    private final LearningMetricsRepository repository;
    private final LearningRuntimeStateService runtimeStateService;
    private final PythonInternalClient pythonInternalClient;
    private final NotificationMapper notificationMapper;

    @Value("${verbot.learning.auto-degrade-enabled:${VERBOT_LEARNING_AUTO_DEGRADE_ENABLED:false}}")
    private boolean autoDegradeEnabled = false;

    @Value("${verbot.learning.auto-degrade-rework-rise-threshold:0.02}")
    private double reworkRiseThreshold = 0.02;

    @Value("${verbot.learning.auto-degrade-contradiction-threshold:0.4}")
    private double contradictionThreshold = 0.4;

    @Value("${verbot.learning.auto-degrade-min-daily-samples:5}")
    private int minDailySamples = 5;

    @Value("${verbot.learning.auto-degrade-feedback-window-days:7}")
    private int feedbackWindowDays = 7;

    @Value("${verbot.learning.auto-degrade-min-feedback-samples:20}")
    private int minFeedbackSamples = 20;

    public LearningAutoDegradeService(LearningMetricsRepository repository,
                                      LearningRuntimeStateService runtimeStateService,
                                      PythonInternalClient pythonInternalClient,
                                      NotificationMapper notificationMapper) {
        this.repository = repository;
        this.runtimeStateService = runtimeStateService;
        this.pythonInternalClient = pythonInternalClient;
        this.notificationMapper = notificationMapper;
    }

    public record Decision(boolean degrade, String reason, Map<String, Object> metrics) {
    }

    public record RunResult(boolean degraded, String reason, String skipped, Map<String, Object> metrics) {
        static RunResult skipped(String reason, Map<String, Object> metrics) {
            return new RunResult(false, null, reason, metrics == null ? Map.of() : metrics);
        }
    }

    @Scheduled(fixedDelayString = "${verbot.learning.auto-degrade-scan-ms:3600000}",
            initialDelayString = "${verbot.learning.auto-degrade-initial-delay-ms:60000}")
    public void poll() {
        if (!autoDegradeEnabled) {
            return;
        }
        try {
            RunResult result = runOnce(LocalDateTime.now());
            if (result.degraded()) {
                log.warn("学习适应自动降级已生效：reason={} metrics={}", result.reason(), result.metrics());
            }
        } catch (RuntimeException e) {
            log.warn("学习适应自动降级轮询失败：{}", e.getClass().getSimpleName());
        }
    }

    /**
     * 纯判定：给定每日任务量与窗口反馈统计，判断是否触发自动降级。
     */
    public static Decision evaluate(List<DailyTaskStats> daily,
                                    FeedbackStats feedback,
                                    int minDailySamples,
                                    double reworkRiseThreshold,
                                    double contradictionThreshold,
                                    int minFeedbackSamples) {
        Map<String, Object> metrics = new LinkedHashMap<>();
        List<DailyTaskStats> valid = new ArrayList<>();
        if (daily != null) {
            for (DailyTaskStats item : daily) {
                if (item != null && item.day() != null && item.total() > 0) {
                    valid.add(item);
                }
            }
        }
        valid.sort((a, b) -> a.day().compareTo(b.day()));
        if (valid.size() >= 3) {
            List<DailyTaskStats> lastThree = valid.subList(valid.size() - 3, valid.size());
            DailyTaskStats d1 = lastThree.get(0);
            DailyTaskStats d2 = lastThree.get(1);
            DailyTaskStats d3 = lastThree.get(2);
            double r1 = (double) d1.reworked() / d1.total();
            double r2 = (double) d2.reworked() / d2.total();
            double r3 = (double) d3.reworked() / d3.total();
            boolean consecutive = d2.day().equals(d1.day().plusDays(1))
                    && d3.day().equals(d2.day().plusDays(1));
            boolean enoughSamples = d1.total() >= minDailySamples
                    && d2.total() >= minDailySamples && d3.total() >= minDailySamples;
            metrics.put("rework_r1", round4(r1));
            metrics.put("rework_r2", round4(r2));
            metrics.put("rework_r3", round4(r3));
            metrics.put("rework_rise", round4(r3 - r1));
            if (consecutive && enoughSamples && r2 > r1 && r3 > r2
                    && (r3 - r1) > reworkRiseThreshold) {
                metrics.put("days", List.of(d1.day().toString(), d2.day().toString(), d3.day().toString()));
                return new Decision(true, "rework_rate_rise", metrics);
            }
        }
        long feedbackTotal = feedback == null ? 0 : feedback.total();
        long contradiction = feedback == null ? 0 : feedback.contradiction();
        double contradictionRate = feedbackTotal <= 0
                ? 0.0 : (double) contradiction / feedbackTotal;
        metrics.put("feedback_total", feedbackTotal);
        metrics.put("contradiction_count", contradiction);
        metrics.put("memory_contradiction_rate", round4(contradictionRate));
        if (feedbackTotal >= minFeedbackSamples && contradictionRate > contradictionThreshold) {
            return new Decision(true, "memory_contradiction_rate", metrics);
        }
        return new Decision(false, null, metrics);
    }

    /**
     * 执行一次检查（可测试注入 now）：命中则写覆盖、写审计并发送站内通知。
     */
    public RunResult runOnce(LocalDateTime now) {
        if (!autoDegradeEnabled) {
            return RunResult.skipped("disabled", Map.of());
        }
        LearningRuntimeStateData runtime;
        try {
            runtime = pythonInternalClient.getLearningRuntimeState();
        } catch (RuntimeException e) {
            log.warn("读取 Python 学习运行时状态失败，跳过自动降级检查：{}", e.getClass().getSimpleName());
            return RunResult.skipped("python_unavailable", Map.of());
        }
        boolean enforceActive = runtime != null
                && (isEnforce(runtime.getUtilityRerankMode()) || isEnforce(runtime.getHybridMode()));
        if (!enforceActive) {
            return RunResult.skipped("not_enforce", Map.of());
        }
        Map<String, Object> existing = runtimeStateService.getOverride();
        if (!existing.isEmpty()) {
            return RunResult.skipped("already_degraded", Map.of());
        }
        LocalDateTime current = now == null ? LocalDateTime.now() : now;
        LocalDateTime from = current.toLocalDate().minusDays(4).atStartOfDay();
        LocalDateTime to = current.toLocalDate().plusDays(1).atStartOfDay();
        List<DailyTaskStats> daily = repository.dailyTaskStats(from, to);
        FeedbackStats feedback = repository.globalFeedbackStats(
                current.minusDays(Math.max(1, feedbackWindowDays)));
        Decision decision = evaluate(daily, feedback, minDailySamples, reworkRiseThreshold,
                contradictionThreshold, minFeedbackSamples);
        if (!decision.degrade()) {
            return new RunResult(false, null, "healthy", decision.metrics());
        }
        runtimeStateService.applyDegrade(decision.reason(), decision.metrics());
        try {
            repository.recordSystemLog("learning",
                    "learning_auto_degrade reason=" + decision.reason()
                            + " metrics=" + decision.metrics());
        } catch (RuntimeException e) {
            log.warn("自动降级审计日志写入失败：{}", e.getClass().getSimpleName());
        }
        notifyUsers(decision, current);
        return new RunResult(true, decision.reason(), null, decision.metrics());
    }

    private void notifyUsers(Decision decision, LocalDateTime now) {
        List<Long> userIds;
        try {
            userIds = repository.activeUserIds();
        } catch (RuntimeException e) {
            log.warn("读取通知接收用户失败，跳过站内通知：{}", e.getClass().getSimpleName());
            return;
        }
        String content = "学习适应自动降级已生效（原因：" + decision.reason()
                + "），记忆效用重排与混合检索已切回 shadow（仅记录对比、不改变注入内容）。"
                + "当前指标：" + decision.metrics() + "。请按运维手册排查后人工恢复。";
        for (Long userId : userIds) {
            if (userId == null || userId <= 0) {
                continue;
            }
            try {
                Notification notification = new Notification();
                notification.setUserId(userId);
                notification.setType("system_update");
                notification.setTitle("学习适应已自动降级为 shadow");
                notification.setContent(content.length() > 1000 ? content.substring(0, 1000) : content);
                notification.setIsRead(false);
                notification.setCreatedAt(now);
                notification.setUpdatedAt(now);
                notificationMapper.insert(notification);
            } catch (RuntimeException e) {
                log.warn("自动降级站内通知写入失败：user_id={} error={}",
                        userId, e.getClass().getSimpleName());
            }
        }
    }

    private static boolean isEnforce(String mode) {
        return mode != null && "enforce".equalsIgnoreCase(mode.trim());
    }

    private static double round4(double value) {
        return Math.round(value * 10000.0) / 10000.0;
    }

    // 包级可见：供单测直接设置开关/阈值而不启动 Spring
    void setAutoDegradeEnabled(boolean value) {
        this.autoDegradeEnabled = value;
    }

    void setReworkRiseThreshold(double value) {
        this.reworkRiseThreshold = value;
    }

    void setContradictionThreshold(double value) {
        this.contradictionThreshold = value;
    }

    void setMinDailySamples(int value) {
        this.minDailySamples = value;
    }

    void setFeedbackWindowDays(int value) {
        this.feedbackWindowDays = value;
    }

    void setMinFeedbackSamples(int value) {
        this.minFeedbackSamples = value;
    }
}
