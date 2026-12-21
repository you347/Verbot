package com.verbot.learning.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.learning.dto.LearningRuntimeStateData;
import com.verbot.learning.repository.LearningMetricsRepository;
import com.verbot.learning.repository.LearningMetricsRepository.DailyTaskStats;
import com.verbot.learning.repository.LearningMetricsRepository.FeedbackStats;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyDouble;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyMap;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LearningAutoDegradeServiceTest {

    @Mock
    private LearningMetricsRepository repository;
    @Mock
    private LearningRuntimeStateService runtimeStateService;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private NotificationMapper notificationMapper;

    private LearningAutoDegradeService service;

    @BeforeEach
    void setUp() {
        service = new LearningAutoDegradeService(repository, runtimeStateService,
                pythonInternalClient, notificationMapper);
        service.setAutoDegradeEnabled(true);
        service.setReworkRiseThreshold(0.02);
        service.setContradictionThreshold(0.4);
        service.setMinDailySamples(5);
        service.setFeedbackWindowDays(7);
        service.setMinFeedbackSamples(20);
    }

    private static DailyTaskStats day(int dayOffset, long total, long reworked) {
        return new DailyTaskStats(LocalDate.of(2026, 12, 18).plusDays(dayOffset), total, reworked);
    }

    private static LearningRuntimeStateData enforceState() {
        LearningRuntimeStateData state = new LearningRuntimeStateData();
        state.setLearningFeedbackEnabled(true);
        state.setUtilityRerankMode("enforce");
        state.setHybridMode("enforce");
        return state;
    }

    @Test
    @DisplayName("纯判定：连续 3 天 rework_rate 单调上升且升幅 > 2pp → 触发")
    void evaluate_reworkRise() {
        var decision = LearningAutoDegradeService.evaluate(
                List.of(day(0, 10, 1), day(1, 10, 2), day(2, 10, 4)),
                new FeedbackStats(50, 20, 5), 5, 0.02, 0.4, 20);
        assertTrue(decision.degrade());
        assertEquals("rework_rate_rise", decision.reason());
        assertEquals(0.3, decision.metrics().get("rework_rise"));
    }

    @Test
    @DisplayName("纯判定：样本不足/不连续/升幅不足均不触发")
    void evaluate_guardrails() {
        assertFalse(LearningAutoDegradeService.evaluate(
                List.of(day(0, 4, 0), day(1, 4, 2), day(2, 4, 4)),
                new FeedbackStats(10, 2, 1), 5, 0.02, 0.4, 20).degrade());
        assertFalse(LearningAutoDegradeService.evaluate(
                List.of(day(0, 10, 1), day(1, 10, 2), day(3, 10, 4)),
                new FeedbackStats(10, 2, 1), 5, 0.02, 0.4, 20).degrade());
        assertFalse(LearningAutoDegradeService.evaluate(
                List.of(day(0, 10, 1), day(1, 10, 1), day(2, 10, 1)),
                new FeedbackStats(10, 2, 1), 5, 0.02, 0.4, 20).degrade());
    }

    @Test
    @DisplayName("纯判定：memory_contradiction_rate 超阈值触发（样本足额）")
    void evaluate_contradiction() {
        var decision = LearningAutoDegradeService.evaluate(
                List.of(), new FeedbackStats(20, 10, 9), 5, 0.02, 0.4, 20);
        assertTrue(decision.degrade());
        assertEquals("memory_contradiction_rate", decision.reason());
        assertFalse(LearningAutoDegradeService.evaluate(
                List.of(), new FeedbackStats(19, 15, 4), 5, 0.02, 0.4, 20).degrade());
    }

    @Test
    @DisplayName("runOnce：enforce 且命中 → 写 Redis 覆盖 + 审计 + 站内通知")
    void runOnce_degrades_and_notifies() {
        when(pythonInternalClient.getLearningRuntimeState()).thenReturn(enforceState());
        when(runtimeStateService.getOverride()).thenReturn(Map.of());
        when(repository.dailyTaskStats(any(), any())).thenReturn(
                List.of(day(0, 10, 1), day(1, 10, 2), day(2, 10, 4)));
        when(repository.globalFeedbackStats(any())).thenReturn(new FeedbackStats(50, 20, 5));
        when(repository.activeUserIds()).thenReturn(List.of(7L));
        when(notificationMapper.insert(any(Notification.class))).thenReturn(1);

        LocalDateTime now = LocalDateTime.of(2026, 12, 21, 10, 0);
        LearningAutoDegradeService.RunResult result = service.runOnce(now);

        assertTrue(result.degraded());
        assertEquals("rework_rate_rise", result.reason());
        verify(runtimeStateService).applyDegrade(eq("rework_rate_rise"), anyMap());
        verify(repository).recordSystemLog(eq("learning"), anyString());
        ArgumentCaptor<Notification> captor = ArgumentCaptor.forClass(Notification.class);
        verify(notificationMapper).insert(captor.capture());
        Notification notification = captor.getValue();
        assertEquals(7L, notification.getUserId());
        assertEquals("system_update", notification.getType());
        assertEquals(false, notification.getIsRead());
        assertTrue(notification.getContent().contains("rework_rate_rise"));
    }

    @Test
    @DisplayName("runOnce：开关关闭/非 enforce/已降级均跳过")
    void runOnce_skips() {
        service.setAutoDegradeEnabled(false);
        assertTrue(service.runOnce(LocalDateTime.now()).skipped().equals("disabled"));

        service.setAutoDegradeEnabled(true);
        LearningRuntimeStateData shadow = new LearningRuntimeStateData();
        shadow.setUtilityRerankMode("shadow");
        shadow.setHybridMode("shadow");
        when(pythonInternalClient.getLearningRuntimeState()).thenReturn(shadow);
        assertEquals("not_enforce", service.runOnce(LocalDateTime.now()).skipped());

        when(pythonInternalClient.getLearningRuntimeState()).thenReturn(enforceState());
        when(runtimeStateService.getOverride()).thenReturn(Map.of("reason", "rework_rate_rise"));
        assertEquals("already_degraded", service.runOnce(LocalDateTime.now()).skipped());
        verify(runtimeStateService, never()).applyDegrade(anyString(), anyMap());
        verify(notificationMapper, never()).insert(any(Notification.class));
    }

    @Test
    @DisplayName("runOnce：Python 不可用 fail-soft 跳过")
    void runOnce_pythonUnavailable() {
        when(pythonInternalClient.getLearningRuntimeState())
                .thenThrow(new IllegalStateException("python down"));
        assertEquals("python_unavailable", service.runOnce(LocalDateTime.now()).skipped());
        verify(repository, never()).dailyTaskStats(any(), any());
    }
}
