package com.verbot.harness.recovery.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.harness.recovery.eligibility.RecoveryDecision;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityService;
import com.verbot.harness.recovery.execution.RecoveryExecutionException;
import com.verbot.harness.recovery.execution.RecoveryExecutionResult;
import com.verbot.harness.recovery.execution.RecoveryExecutionService;
import com.verbot.harness.recovery.service.RecoveryStatusService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.util.Map;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.when;

/** {@link InternalRecoveryController} 单元测试（H3-02 内部触发入口）。 */
@ExtendWith(MockitoExtension.class)
class InternalRecoveryControllerTest {

    private static final long TASK_ID = 42L;

    private static final String SOURCE_RUN = "11111111-1111-4111-8111-111111111111";

    private static final String TARGET_RUN = "22222222-2222-4222-8222-222222222222";

    private static final String RECOVERY_ID = "44444444-4444-4444-8444-444444444444";

    @Mock
    private RecoveryExecutionService executionService;

    @Mock
    private RecoveryStatusService statusService;

    private InternalRecoveryController controller;

    @BeforeEach
    void setUp() {
        controller = new InternalRecoveryController(executionService, statusService);
    }

    private static RecoveryRunRequest request() {
        RecoveryRunRequest request = new RecoveryRunRequest();
        request.setTaskId(TASK_ID);
        request.setSourceRunId(SOURCE_RUN);
        return request;
    }

    @Test
    @DisplayName("成功：返回 recovery/target/policy/decision 脱敏投影")
    void runReturnsExecutionResult() {
        RecoveryDecision decision = RecoveryDecision.allow(
                RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG,
                Map.of("interrupts", 1, "boundary", "waiting_input"));
        when(executionService.execute(TASK_ID, SOURCE_RUN)).thenReturn(
                new RecoveryExecutionResult(RECOVERY_ID, SOURCE_RUN, TARGET_RUN,
                        RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG, decision));

        ApiResponse<RecoveryRunData> response = controller.run(request());

        assertEquals(200, response.getCode());
        RecoveryRunData data = response.getData();
        assertEquals(RECOVERY_ID, data.recoveryId());
        assertEquals(SOURCE_RUN, data.sourceRunId());
        assertEquals(TARGET_RUN, data.targetRunId());
        assertEquals(RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG, data.policy());
        assertTrue(data.decision().allowed());
        assertEquals("ELIGIBLE", data.decision().reasonCode());
        assertEquals(1, data.decision().evidence().get("interrupts"));
        assertFalse(data.decision().evidence().containsKey("message"), "evidence 不得带正文");
    }

    @Test
    @DisplayName("执行层异常原样抛出（由 RecoveryExceptionHandler 映射 HTTP）")
    void runPropagatesExecutionException() {
        when(executionService.execute(TASK_ID, SOURCE_RUN))
                .thenThrow(new RecoveryExecutionException(
                        RecoveryExecutionException.NOT_ELIGIBLE, "恢复资格判定拒绝"));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> controller.run(request()));
        assertEquals(RecoveryExecutionException.NOT_ELIGIBLE, ex.getReasonCode());
    }

    @Test
    @DisplayName("状态查询：命中返回脱敏投影；不存在抛 RECOVERY_NOT_FOUND")
    void statusProjectionAndNotFound() {
        RecoveryStatusData data = new RecoveryStatusData(
                RECOVERY_ID, "dispatching", TASK_ID, "waiting_input",
                SOURCE_RUN, TARGET_RUN, "pending");
        when(statusService.find(RECOVERY_ID)).thenReturn(Optional.of(data));

        ApiResponse<RecoveryStatusData> response = controller.status(RECOVERY_ID);
        assertEquals(200, response.getCode());
        assertEquals("dispatching", response.getData().status());
        assertEquals("pending", response.getData().targetRunState());

        when(statusService.find("missing")).thenReturn(Optional.empty());
        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> controller.status("missing"));
        assertEquals(RecoveryExecutionException.RECOVERY_NOT_FOUND, ex.getReasonCode());
    }
}