package com.verbot.learning.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.learning.dto.LearningDecayData;
import com.verbot.learning.repository.LearningMaintenanceRepository;
import com.verbot.learning.repository.LearningMaintenanceRepository.GlobalMemoryUtilityRow;
import com.verbot.learning.repository.LearningMetricsRepository;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.math.BigDecimal;
import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyDouble;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LearningDecayJobTest {

    @Mock
    private LearningMaintenanceRepository maintenanceRepository;
    @Mock
    private LearningMetricsRepository metricsRepository;
    @Mock
    private PythonInternalClient pythonInternalClient;

    private LearningDecayJob job;

    @BeforeEach
    void setUp() {
        job = new LearningDecayJob(maintenanceRepository, metricsRepository, pythonInternalClient);
        job.setDecayEnabled(true);
        job.setMinDays(1.0);
        job.setBatchSize(1000);
    }

    @Test
    @DisplayName("90 天半衰期与夹紧：0.8→0.65；0.5 不变；越界夹紧")
    void decay_formula() {
        assertEquals(new BigDecimal("0.650"), LearningDecayJob.decay(new BigDecimal("0.800"), 90));
        assertEquals(new BigDecimal("0.500"), LearningDecayJob.decay(new BigDecimal("0.500"), 90));
        assertEquals(new BigDecimal("0.950"), LearningDecayJob.decay(new BigDecimal("0.990"), 0));
        // 先夹紧到 [0.05, 0.95] 再按 90 天半衰期衰减：0.05 → 0.5+(0.05-0.5)*0.5 = 0.275
        assertEquals(new BigDecimal("0.275"), LearningDecayJob.decay(new BigDecimal("0.010"), 90));
        assertEquals(new BigDecimal("0.798"), LearningDecayJob.decay(new BigDecimal("0.800"), 1));
    }

    @Test
    @DisplayName("默认关闭：零 DB/HTTP 调用")
    void disabled_noCalls() {
        job.setDecayEnabled(false);
        LearningDecayJob.RunResult result = job.runOnce(LocalDateTime.now());
        assertTrue(result.disabled());
        verify(maintenanceRepository, never()).listGlobalDecayCandidates(anyInt());
        verify(pythonInternalClient, never()).triggerLearningDecay(anyDouble(), anyInt());
    }

    @Test
    @DisplayName("开启：共享记忆带 version 乐观锁更新，私有记忆经 Python 端点衰减")
    void enabled_updatesGlobalAndTriggersPrivate() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 21, 10, 0);
        when(maintenanceRepository.listGlobalDecayCandidates(1000)).thenReturn(List.of(
                new GlobalMemoryUtilityRow(5L, 7L, 2, new BigDecimal("0.800"), now.minusDays(90))
        ));
        when(maintenanceRepository.updateGlobalUtility(eq(5L), eq(7L), eq(2),
                eq(new BigDecimal("0.650")), eq(now))).thenReturn(1);
        LearningDecayData privateData = new LearningDecayData();
        privateData.setScanned(3);
        privateData.setUpdated(2);
        privateData.setSkipped(1);
        when(pythonInternalClient.triggerLearningDecay(1.0, 1000)).thenReturn(privateData);

        LearningDecayJob.RunResult result = job.runOnce(now);

        assertFalse(result.disabled());
        assertEquals(1, result.globalScanned());
        assertEquals(1, result.globalUpdated());
        assertEquals(0, result.globalSkipped());
        assertEquals(2, result.privateUpdated());
        assertFalse(result.privateFailed());
        verify(maintenanceRepository).updateGlobalUtility(5L, 7L, 2, new BigDecimal("0.650"), now);
        verify(pythonInternalClient).triggerLearningDecay(1.0, 1000);
        verify(metricsRepository).recordSystemLog(eq("learning"), anyString());
    }

    @Test
    @DisplayName("私有侧失败 fail-soft：共享记忆更新仍提交")
    void privateFailure_failSoft() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 21, 10, 0);
        when(maintenanceRepository.listGlobalDecayCandidates(1000)).thenReturn(List.of(
                new GlobalMemoryUtilityRow(5L, 7L, 2, new BigDecimal("0.800"), now.minusDays(90))
        ));
        when(maintenanceRepository.updateGlobalUtility(anyLong(), anyLong(), anyInt(), any(), any()))
                .thenReturn(1);
        when(pythonInternalClient.triggerLearningDecay(anyDouble(), anyInt()))
                .thenThrow(new IllegalStateException("python down"));

        LearningDecayJob.RunResult result = job.runOnce(now);
        assertEquals(1, result.globalUpdated());
        assertTrue(result.privateFailed());
    }
}
