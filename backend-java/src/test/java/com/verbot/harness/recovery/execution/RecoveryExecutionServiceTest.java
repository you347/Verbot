package com.verbot.harness.recovery.execution;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.harness.recovery.adapters.RecoveryPythonClient;
import com.verbot.harness.recovery.dto.RecoveryCreateResult;
import com.verbot.harness.recovery.eligibility.RecoveryDecision;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityService;
import com.verbot.harness.recovery.entity.TaskRunRecovery;
import com.verbot.harness.recovery.service.RecoveryException;
import com.verbot.harness.recovery.service.RecoveryState;
import com.verbot.harness.recovery.service.TaskRunRecoveryService;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskRunService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InOrder;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;

import java.time.LocalDateTime;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.inOrder;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link RecoveryExecutionService} 单元测试（H3-02 执行层）。
 *
 * <p>覆盖：成功闭环、Python 重挂失败、H3-01 create 冲突、startRun 失败、资格拒绝、
 * create 幂等命中（不接管）。全部用 fake ports/客户端/服务，不触网、不连库。</p>
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class RecoveryExecutionServiceTest {

    private static final long TASK_ID = 42L;

    private static final long USER_ID = 7L;

    private static final String SOURCE_RUN = "11111111-1111-4111-8111-111111111111";

    private static final String TARGET_RUN = "22222222-2222-4222-8222-222222222222";

    private static final String RECOVERY_ID = "44444444-4444-4444-8444-444444444444";

    @Mock
    private RecoveryEligibilityService eligibilityService;

    @Mock
    private TaskMapper taskMapper;

    @Mock
    private TaskRunService taskRunService;

    @Mock
    private TaskRunRecoveryService recoveryService;

    @Mock
    private RecoveryPythonClient pythonClient;

    @Mock
    private EventStore eventStore;

    @Mock
    private PlatformTransactionManager transactionManager;

    private RecoveryExecutionService service;

    private Task task;

    private TaskRun target;

    private TaskRunRecovery recovery;

    @BeforeEach
    void setUp() {
        when(transactionManager.getTransaction(any()))
                .thenReturn(new SimpleTransactionStatus());
        service = new RecoveryExecutionService(eligibilityService, taskMapper,
                taskRunService, recoveryService, pythonClient, eventStore, transactionManager);

        task = new Task();
        task.setId(TASK_ID);
        task.setUserId(USER_ID);
        task.setAgentId(1L);
        task.setStatus("waiting_input");
        task.setIsDeleted(0);

        target = new TaskRun();
        target.setRunId(TARGET_RUN);
        target.setTaskId(TASK_ID);
        target.setAttemptNo(2);

        recovery = new TaskRunRecovery();
        recovery.setRecoveryId(RECOVERY_ID);
        recovery.setStatus(RecoveryState.PENDING);

        when(taskMapper.selectById(TASK_ID)).thenReturn(task);
        when(eligibilityService.evaluate(eq(TASK_ID), eq(SOURCE_RUN), anyString(), anyString()))
                .thenReturn(RecoveryDecision.allow(
                        RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG, Map.of()));
        when(taskRunService.startRun(task)).thenReturn(target);
        when(recoveryService.create(eq(TASK_ID), eq(USER_ID), eq(SOURCE_RUN),
                eq(TARGET_RUN), anyString(), eq(RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG)))
                .thenReturn(new RecoveryCreateResult(recovery, true));
        when(recoveryService.claim(eq(RECOVERY_ID), anyString(), isNull())).thenReturn(recovery);
        when(recoveryService.transition(eq(RECOVERY_ID), anyString(), anyString()))
                .thenReturn(recovery);
        when(recoveryService.transition(eq(RECOVERY_ID), anyString(), anyString(), any()))
                .thenReturn(recovery);
    }

    @Test
    @DisplayName("成功：评估→startRun→create→claim→dispatching→rehang→markRunning→running→succeeded")
    void executeSuccess() {
        RecoveryExecutionResult result = service.execute(TASK_ID, SOURCE_RUN);

        assertEquals(RECOVERY_ID, result.recoveryId());
        assertEquals(TARGET_RUN, result.targetRunId());
        assertEquals(RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG, result.policy());

        InOrder order = inOrder(eligibilityService, taskRunService, recoveryService,
                pythonClient);
        order.verify(eligibilityService).evaluate(TASK_ID, SOURCE_RUN, "waiting_input",
                RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG);
        order.verify(taskRunService).startRun(task);
        order.verify(recoveryService).create(TASK_ID, USER_ID, SOURCE_RUN, TARGET_RUN,
                "waiting_input", RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG);
        order.verify(recoveryService).claim(eq(RECOVERY_ID), anyString(), isNull());
        order.verify(recoveryService).transition(eq(RECOVERY_ID),
                eq(RecoveryState.DISPATCHING), anyString());
        order.verify(pythonClient).rehang(TASK_ID, SOURCE_RUN, TARGET_RUN, RECOVERY_ID,
                RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG);
        order.verify(taskRunService).markRunning(eq(TARGET_RUN), any(LocalDateTime.class));
        order.verify(recoveryService).transition(eq(RECOVERY_ID),
                eq(RecoveryState.RUNNING), anyString());
        order.verify(recoveryService).transition(eq(RECOVERY_ID),
                eq(RecoveryState.SUCCEEDED), anyString());

        // run_recovery_requested：create/claim 后、DISPATCHING 迁移前写一条（actor=system，短字段）
        ArgumentCaptor<EventStore.BusinessEvent> eventCaptor =
                ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        EventStore.BusinessEvent event = eventCaptor.getValue();
        assertEquals("run_recovery_requested", event.eventType());
        assertEquals("system", event.actor());
        assertEquals(TASK_ID, event.taskId());
        assertEquals(TARGET_RUN, event.runId());
        assertEquals("task:" + TASK_ID + ":recovery:" + RECOVERY_ID + ":requested",
                event.semanticKey());
        assertTrue(event.payloadJson().contains(RECOVERY_ID));
        assertTrue(event.payloadJson().contains(SOURCE_RUN));
        assertTrue(event.payloadJson().contains(TARGET_RUN));
        assertTrue(event.payloadJson().contains(RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG));
        assertFalse(event.payloadJson().contains("正文"), "事件 payload 不得含任务正文");
    }

    @Test
    @DisplayName("Python 重挂失败：recovery failed（脱敏 last_error）+ target run ended(error)+抛出")
    void executePythonFailureCompensates() {
        BusinessException pythonFailure = new BusinessException(ResultCode.INTERNAL_ERROR,
                "Python 重新挂起失败（HTTP 502）");
        org.mockito.Mockito.doThrow(pythonFailure)
                .when(pythonClient).rehang(anyLong(), anyString(), anyString(), anyString(),
                        anyString());

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.EXECUTION_FAILED, ex.getReasonCode());

        ArgumentCaptor<String> errorCaptor = ArgumentCaptor.forClass(String.class);
        verify(recoveryService).transition(eq(RECOVERY_ID), eq(RecoveryState.FAILED),
                anyString(), errorCaptor.capture());
        assertTrue(errorCaptor.getValue().contains("BusinessException"));
        assertTrue(errorCaptor.getValue().length() <= 200);
        verify(taskRunService).markEnded(eq(TARGET_RUN), eq("error"), eq("error"),
                anyString());
        verify(recoveryService, never()).transition(eq(RECOVERY_ID),
                eq(RecoveryState.SUCCEEDED), anyString());
        verify(taskRunService, never()).markRunning(anyString(), any());
    }

    @Test
    @DisplayName("H3-01 create 冲突：target run 收口（superseded/error），不 claim、不重挂")
    void executeCreateConflict() {
        when(recoveryService.create(eq(TASK_ID), eq(USER_ID), eq(SOURCE_RUN),
                eq(TARGET_RUN), anyString(), anyString()))
                .thenThrow(RecoveryException.conflict(RecoveryException.RUN_PAIR_CONFLICT,
                        "同一源 run 与目标 run 已存在恢复记录"));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.EXECUTION_FAILED, ex.getReasonCode());

        verify(recoveryService, never()).claim(anyString(), anyString(), any());
        verify(pythonClient, never()).rehang(anyLong(), anyString(), anyString(), anyString(),
                anyString());
        verify(taskRunService).markEnded(eq(TARGET_RUN), eq("error"), eq("error"),
                anyString());
    }

    @Test
    @DisplayName("create 幂等命中（created=false）：不接管既有恢复，target 收口")
    void executeCreateIdempotentHit() {
        when(recoveryService.create(eq(TASK_ID), eq(USER_ID), eq(SOURCE_RUN),
                eq(TARGET_RUN), anyString(), anyString()))
                .thenReturn(new RecoveryCreateResult(recovery, false));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.ALREADY_EXISTS, ex.getReasonCode());

        verify(recoveryService, never()).claim(anyString(), anyString(), any());
        verify(pythonClient, never()).rehang(anyLong(), anyString(), anyString(), anyString(),
                anyString());
        verify(taskRunService).markEnded(eq(TARGET_RUN), eq("superseded"), isNull(),
                anyString());
    }

    @Test
    @DisplayName("startRun 失败：不创建恢复记录、不重挂，显式抛出")
    void executeStartRunFailure() {
        when(taskRunService.startRun(task)).thenThrow(new IllegalStateException("active run"));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.EXECUTION_FAILED, ex.getReasonCode());

        verify(recoveryService, never()).create(anyLong(), anyLong(), anyString(), anyString(),
                anyString(), anyString());
        verify(recoveryService, never()).claim(anyString(), anyString(), any());
        verify(pythonClient, never()).rehang(anyLong(), anyString(), anyString(), anyString(),
                anyString());
    }

    @Test
    @DisplayName("startRun 状态冲突（active run）：映射 409 ALREADY_EXISTS，不当作 502")
    void executeStartRunStateConflict() {
        when(taskRunService.startRun(task)).thenThrow(
                new BusinessException(ResultCode.PARAM_INVALID, "任务已有进行中的运行实例"));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.ALREADY_EXISTS, ex.getReasonCode());
        verify(recoveryService, never()).create(anyLong(), anyLong(), anyString(),
                anyString(), anyString(), anyString());
    }

    @Test
    @DisplayName("资格拒绝：不创建 run/恢复记录（fail-closed）")
    void executeNotEligible() {
        when(eligibilityService.evaluate(eq(TASK_ID), eq(SOURCE_RUN), anyString(), anyString()))
                .thenReturn(RecoveryDecision.deny(
                        RecoveryEligibilityService.CHECKPOINT_DIRTY,
                        RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG, Map.of()));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.NOT_ELIGIBLE, ex.getReasonCode());
        assertTrue(ex.getMessage().contains(RecoveryEligibilityService.CHECKPOINT_DIRTY));

        verify(taskRunService, never()).startRun(any(Task.class));
        verify(recoveryService, never()).create(anyLong(), anyLong(), anyString(), anyString(),
                anyString(), anyString());
    }

    @Test
    @DisplayName("claim 失败：recovery 旁路 failed + target 收口")
    void executeClaimFailure() {
        when(recoveryService.claim(eq(RECOVERY_ID), anyString(), isNull()))
                .thenThrow(RecoveryException.conflict(RecoveryException.CLAIM_LOST,
                        "claim 竞争失败"));

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.EXECUTION_FAILED, ex.getReasonCode());

        verify(recoveryService).transition(eq(RECOVERY_ID), eq(RecoveryState.FAILED),
                anyString(), anyString());
        verify(taskRunService).markEnded(eq(TARGET_RUN), eq("error"), eq("error"),
                anyString());
        verify(pythonClient, never()).rehang(anyLong(), anyString(), anyString(), anyString(),
                anyString());
    }

    @Test
    @DisplayName("run_recovery_requested 事件写入失败：fail-closed 补偿（recovery failed + target 收口，不重挂）")
    void executeEventWriteFailureCompensates() {
        doThrow(new IllegalStateException("event store down"))
                .when(eventStore).appendBusinessEvent(any());

        RecoveryExecutionException ex = assertThrows(RecoveryExecutionException.class,
                () -> service.execute(TASK_ID, SOURCE_RUN));
        assertEquals(RecoveryExecutionException.EXECUTION_FAILED, ex.getReasonCode());

        verify(recoveryService).transition(eq(RECOVERY_ID), eq(RecoveryState.FAILED),
                anyString(), anyString());
        verify(taskRunService).markEnded(eq(TARGET_RUN), eq("error"), eq("error"),
                anyString());
        verify(pythonClient, never()).rehang(anyLong(), anyString(), anyString(), anyString(),
                anyString());
        verify(recoveryService, never()).transition(eq(RECOVERY_ID),
                eq(RecoveryState.SUCCEEDED), anyString());
    }
}