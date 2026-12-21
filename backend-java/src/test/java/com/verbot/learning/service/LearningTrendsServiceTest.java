package com.verbot.learning.service;

import com.verbot.learning.dto.LearningTrendPoint;
import com.verbot.learning.dto.LearningTrendsData;
import com.verbot.learning.repository.LearningMetricsRepository;
import com.verbot.learning.repository.LearningMetricsRepository.DailyFeedbackStats;
import com.verbot.learning.repository.LearningMetricsRepository.DailyUserTaskStats;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDate;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LearningTrendsServiceTest {

    @Mock
    private LearningMetricsRepository repository;
    @Mock
    private LearningRuntimeStateService runtimeStateService;

    @Test
    @DisplayName("按自然日补齐空点、聚合比率并回显降级状态")
    void trends_buildsDailyPoints() {
        LearningTrendsService service = new LearningTrendsService(repository, runtimeStateService);
        LocalDate today = LocalDate.now();
        when(repository.dailyTaskStatsForUser(eq(7L), any(), any())).thenReturn(List.of(
                new DailyUserTaskStats(today, 4, 3, 1, 2)));
        when(repository.dailyFeedbackStatsForUser(eq(7L), any(), any())).thenReturn(List.of(
                new DailyFeedbackStats(today, 5, 4, 1)));
        when(runtimeStateService.getOverride()).thenReturn(
                Map.of("reason", "rework_rate_rise", "degraded_at", "2026-12-21T10:00:00"));

        LearningTrendsData data = service.trends(7L, 3);

        assertEquals(3, data.getDays());
        assertEquals(3, data.getPoints().size());
        assertTrue(data.isDegraded());
        assertEquals("rework_rate_rise", data.getDegradeReason());
        LearningTrendPoint last = data.getPoints().get(2);
        assertEquals(today, last.getDate());
        assertEquals(4, last.getTotalTasks());
        assertEquals(3, last.getCompletedTasks());
        assertEquals(0.75, last.getCompletionRate());
        assertEquals(0.25, last.getReworkRate());
        assertEquals(0.5, last.getInterventionRate());
        assertEquals(5, last.getFeedbackTotal());
        assertEquals(0.8, last.getMemoryRecallUsefulRate());
        assertEquals(0.2, last.getMemoryContradictionRate());
        LearningTrendPoint first = data.getPoints().get(0);
        assertEquals(today.minusDays(2), first.getDate());
        assertEquals(0, first.getTotalTasks());
        assertEquals(0.0, first.getCompletionRate());
        assertFalse(data.getPoints().get(1).getDate().isAfter(last.getDate()));
    }
}
