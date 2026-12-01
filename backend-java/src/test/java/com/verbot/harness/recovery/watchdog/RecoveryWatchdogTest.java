package com.verbot.harness.recovery.watchdog;

import com.verbot.harness.recovery.eligibility.RecoveryEligibilityService;
import com.verbot.harness.recovery.execution.RecoveryExecutionException;
import com.verbot.harness.recovery.execution.RecoveryExecutionService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.util.ReflectionTestUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;

/** {@link RecoveryWatchdog} 单元测试（H3-02 自动扫描粗筛 + 单候选失败隔离）。 */
@ExtendWith(MockitoExtension.class)
class RecoveryWatchdogTest {

    private static final String RUN_A = "11111111-1111-4111-8111-111111111111";

    private static final String RUN_B = "22222222-2222-4222-8222-222222222222";

    @Mock
    private RecoveryExecutionService executionService;

    private JdbcTemplate jdbcTemplate;

    @BeforeEach
    void setUp() {
        jdbcTemplate = org.mockito.Mockito.mock(JdbcTemplate.class);
    }

    private RecoveryWatchdog watchdogReturning(List<RecoveryWatchdog.Candidate> candidates) {
        RecoveryWatchdog watchdog = new RecoveryWatchdog(jdbcTemplate, executionService) {
            @Override
            protected List<RecoveryWatchdog.Candidate> findCandidates(LocalDateTime cutoff,
                                                                      int limit) {
                return candidates;
            }
        };
        ReflectionTestUtils.setField(watchdog, "graceSeconds", 30);
        ReflectionTestUtils.setField(watchdog, "maxCandidates", 20);
        return watchdog;
    }

    @Test
    @DisplayName("逐候选执行；单个资格拒绝不阻断后续")
    void sweepContinuesAfterRejection() {
        doThrow(new RecoveryExecutionException(RecoveryExecutionException.NOT_ELIGIBLE,
                "checkpoint 不满足"))
                .when(executionService).execute(1L, RUN_A);
        RecoveryWatchdog watchdog = watchdogReturning(List.of(
                new RecoveryWatchdog.Candidate(1L, RUN_A),
                new RecoveryWatchdog.Candidate(2L, RUN_B)));

        watchdog.sweep();

        verify(executionService).execute(1L, RUN_A);
        verify(executionService).execute(2L, RUN_B);
    }

    @Test
    @DisplayName("非法候选（task_id<=0 / run_id 空）跳过，不调用执行层")
    void sweepSkipsInvalidCandidates() {
        RecoveryWatchdog watchdog = watchdogReturning(List.of(
                new RecoveryWatchdog.Candidate(0L, RUN_A),
                new RecoveryWatchdog.Candidate(3L, null),
                new RecoveryWatchdog.Candidate(4L, "  ")));

        watchdog.sweep();

        verify(executionService, never()).execute(anyLong(), anyString());
    }

    @Test
    @DisplayName("候选查询异常只记日志，不上抛")
    void sweepQueryFailureIsIsolated() {
        RecoveryWatchdog watchdog = new RecoveryWatchdog(jdbcTemplate, executionService) {
            @Override
            protected List<RecoveryWatchdog.Candidate> findCandidates(LocalDateTime cutoff,
                                                                      int limit) {
                throw new IllegalStateException("db down");
            }
        };
        ReflectionTestUtils.setField(watchdog, "graceSeconds", 30);
        ReflectionTestUtils.setField(watchdog, "maxCandidates", 20);

        assertDoesNotThrow(watchdog::sweep);
        verify(executionService, never()).execute(anyLong(), anyString());
    }

    @Test
    @DisplayName("空候选不执行")
    void sweepWithNoCandidates() {
        watchdogReturning(List.of()).sweep();
        verify(executionService, never()).execute(anyLong(), anyString());
    }

    @Test
    @DisplayName("候选 SQL 行映射：task_id/source_run_id 大小写不敏感")
    void findCandidatesMapsRows() {
        List<Object> capturedArgs = new ArrayList<>();
        JdbcTemplate stub = new JdbcTemplate() {
            @Override
            public List<Map<String, Object>> queryForList(String sql, Object... args) {
                capturedArgs.addAll(List.of(args));
                return List.of(
                        Map.of("TASK_ID", 42L, "SOURCE_RUN_ID", RUN_A),
                        Map.of("task_id", "43", "source_run_id", " " + RUN_B + " "));
            }
        };
        RecoveryWatchdog watchdog = new RecoveryWatchdog(stub, executionService);

        List<RecoveryWatchdog.Candidate> candidates =
                watchdog.findCandidates(LocalDateTime.of(2026, 12, 1, 0, 0), 10);

        assertEquals(2, candidates.size());
        assertEquals(42L, candidates.get(0).taskId());
        assertEquals(RUN_A, candidates.get(0).sourceRunId());
        assertEquals(43L, candidates.get(1).taskId());
        assertEquals(RUN_B, candidates.get(1).sourceRunId());
        assertEquals(2, capturedArgs.size(), "SQL 绑定 cutoff + limit 两个参数");
        assertEquals(10, capturedArgs.get(1));
        verify(executionService, times(0)).execute(anyLong(), anyString());
    }

    @Test
    @DisplayName("策略常量与执行层一致（防止看门狗/评估器漂移）")
    void policyConstantMatchesEligibility() {
        assertEquals("waiting_input_rehang",
                RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG);
    }
}