package com.verbot.learning.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningTrendPoint;
import com.verbot.learning.dto.LearningTrendsData;
import com.verbot.learning.repository.LearningMetricsRepository;
import com.verbot.learning.repository.LearningMetricsRepository.DailyFeedbackStats;
import com.verbot.learning.repository.LearningMetricsRepository.DailyUserTaskStats;

import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * LA-15 长期指标看板数据（按自然日趋势，owner-only，最多 90 天）。
 */
@Service
public class LearningTrendsService {

    private static final int DEFAULT_DAYS = 30;
    private static final int MAX_DAYS = 90;

    private final LearningMetricsRepository repository;
    private final LearningRuntimeStateService runtimeStateService;

    public LearningTrendsService(LearningMetricsRepository repository,
                                 LearningRuntimeStateService runtimeStateService) {
        this.repository = repository;
        this.runtimeStateService = runtimeStateService;
    }

    public LearningTrendsData trends(long userId, Integer daysRaw) {
        if (userId <= 0) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
        int days = daysRaw == null || daysRaw <= 0 ? DEFAULT_DAYS : daysRaw;
        if (days > MAX_DAYS) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "days 最多 " + MAX_DAYS);
        }
        LocalDateTime now = LocalDateTime.now();
        LocalDate startDate = now.toLocalDate().minusDays(days - 1L);
        LocalDateTime from = startDate.atStartOfDay();
        LocalDateTime to = now.toLocalDate().plusDays(1).atStartOfDay();

        Map<LocalDate, DailyUserTaskStats> taskByDay = new HashMap<>();
        for (DailyUserTaskStats item : repository.dailyTaskStatsForUser(userId, from, to)) {
            if (item.day() != null) {
                taskByDay.put(item.day(), item);
            }
        }
        Map<LocalDate, DailyFeedbackStats> feedbackByDay = new HashMap<>();
        for (DailyFeedbackStats item : repository.dailyFeedbackStatsForUser(userId, from, to)) {
            if (item.day() != null) {
                feedbackByDay.put(item.day(), item);
            }
        }
        List<LearningTrendPoint> points = new ArrayList<>();
        for (int offset = 0; offset < days; offset++) {
            LocalDate day = startDate.plusDays(offset);
            DailyUserTaskStats task = taskByDay.get(day);
            DailyFeedbackStats feedback = feedbackByDay.get(day);
            LearningTrendPoint point = new LearningTrendPoint();
            point.setDate(day);
            long total = task == null ? 0 : task.total();
            long completed = task == null ? 0 : task.completed();
            long reworked = task == null ? 0 : task.reworked();
            long intervened = task == null ? 0 : task.intervened();
            long feedbackTotal = feedback == null ? 0 : feedback.total();
            long useful = feedback == null ? 0 : feedback.useful();
            long contradiction = feedback == null ? 0 : feedback.contradiction();
            point.setTotalTasks(total);
            point.setCompletedTasks(completed);
            point.setCompletionRate(ratio(completed, total));
            point.setReworkRate(ratio(reworked, total));
            point.setInterventionRate(ratio(intervened, total));
            point.setFeedbackTotal(feedbackTotal);
            point.setMemoryRecallUsefulRate(ratio(useful, feedbackTotal));
            point.setMemoryContradictionRate(ratio(contradiction, feedbackTotal));
            points.add(point);
        }

        LearningTrendsData data = new LearningTrendsData();
        data.setDays(days);
        data.setSince(from);
        data.setGeneratedAt(now);
        data.setPoints(points);
        Map<String, Object> override = runtimeStateService.getOverride();
        data.setDegraded(!override.isEmpty());
        Object reason = override.get("reason");
        data.setDegradeReason(reason == null ? null : String.valueOf(reason));
        Object degradedAt = override.get("degraded_at");
        data.setDegradedAt(degradedAt == null ? null : String.valueOf(degradedAt));
        return data;
    }

    private static double ratio(long numerator, long denominator) {
        if (denominator <= 0) {
            return 0.0;
        }
        return BigDecimal.valueOf(numerator)
                .divide(BigDecimal.valueOf(denominator), 4, RoundingMode.HALF_UP)
                .doubleValue();
    }
}
