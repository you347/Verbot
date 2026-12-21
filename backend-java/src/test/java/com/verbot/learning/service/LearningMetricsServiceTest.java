package com.verbot.learning.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningMetricsData;
import com.verbot.learning.repository.LearningMetricsRepository;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * LA-2 / LA-10 学习指标聚合服务单测（Mockito，不连 MySQL）。
 */
@ExtendWith(MockitoExtension.class)
class LearningMetricsServiceTest {

    @Mock
    private LearningMetricsRepository repository;

    private LearningMetricsService service;

    @BeforeEach
    void setUp() {
        service = new LearningMetricsService(repository);
    }

    @Test
    @DisplayName("正常：按窗口聚合 8 类指标并四舍五入")
    void metrics_aggregatesRates() {
        when(repository.taskStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.TaskStats(4, 3, 2, 1, 1));
        when(repository.feedbackStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.FeedbackStats(5, 2, 1));
        when(repository.skillDraftStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.SkillDraftStats(4, 1));
        when(repository.tokenStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.TokenStats(1000, 137));

        LearningMetricsData data = service.metrics(7L, "7d");

        assertEquals("7d", data.getWindow());
        assertEquals(4, data.getTotalTasks());
        assertEquals(3, data.getCompletedTasks());
        assertEquals(0.75, data.getCompletionRate());
        assertEquals(0.5, data.getReworkRate());
        assertEquals(0.25, data.getInterventionRate());
        assertEquals(1, data.getFakeCompletionCount());
        assertEquals(5, data.getMemoryFeedbackCount());
        assertEquals(0.4, data.getMemoryRecallUsefulRate());
        assertEquals(0.2, data.getMemoryContradictionRate());
        assertEquals(0.25, data.getSkillDraftAdoptionRate());
        assertEquals(0.137, data.getReflectionCostRatio());
        verify(repository).taskStats(eq(7L), any(LocalDateTime.class));
    }

    @Test
    @DisplayName("空数据：所有比率为 0，不除零")
    void metrics_emptyDataYieldsZeroRates() {
        when(repository.taskStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.TaskStats(0, 0, 0, 0, 0));
        when(repository.feedbackStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.FeedbackStats(0, 0, 0));
        when(repository.skillDraftStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.SkillDraftStats(0, 0));
        when(repository.tokenStats(eq(7L), any())).thenReturn(
                new LearningMetricsRepository.TokenStats(0, 0));

        LearningMetricsData data = service.metrics(7L, "24h");
        assertEquals(0.0, data.getCompletionRate());
        assertEquals(0.0, data.getMemoryRecallUsefulRate());
        assertEquals(0.0, data.getSkillDraftAdoptionRate());
        assertEquals(0.0, data.getReflectionCostRatio());
    }

    @Test
    @DisplayName("window 解析：7d/24h/60m 合法；非法格式/0/超 90 天 → 40001")
    void parseWindow_validates() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 20, 12, 0);
        assertEquals(now.minusDays(7), service.parseSince("7d", now));
        assertEquals(now.minusHours(24), service.parseSince("24H", now));
        assertEquals(now.minusMinutes(60), service.parseSince("60m", now));
        for (String bad : new String[]{"", "7", "d7", "0d", "-1d", "91d", "100000m", "7w"}) {
            BusinessException ex = assertThrows(BusinessException.class, () -> service.parseSince(bad, now));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        }
        assertTrue(service.parseSince("90d", now).isBefore(now));
    }
}
