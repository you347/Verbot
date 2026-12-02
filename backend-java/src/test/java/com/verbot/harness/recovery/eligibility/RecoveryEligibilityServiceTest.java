package com.verbot.harness.recovery.eligibility;

import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.CheckpointSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.MandateSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.RecoveryHistory;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.RunSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.SideEffectSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.TaskSnapshot;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;

import java.time.LocalDateTime;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * {@link RecoveryEligibilityService} 单元测试（H3-02）：纯内存桩，不依赖 DB/Python。
 *
 * <p>钉住：happy path（waiting_input 与 clean 边界）、每个拒绝码至少 1 例、evidence 脱敏、
 * 重复调用确定性、不生成 target_run_id。</p>
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class RecoveryEligibilityServiceTest {

    private static final long TASK_ID = 42L;

    private static final long USER_ID = 7L;

    private static final long AGENT_ID = 9L;

    private static final String SOURCE_RUN = "11111111-1111-4111-8111-111111111111";

    private static final String OTHER_RUN = "22222222-2222-4222-8222-222222222222";

    private static final String REASON = "waiting_input_timeout";

    private static final String POLICY = RecoveryEligibilityService.POLICY_WAITING_INPUT_REHANG;

    private static final LocalDateTime NOW = LocalDateTime.of(2026, 12, 1, 10, 0);

    @Mock
    private RecoveryEligibilityPorts ports;

    private RecoveryEligibilityService service;

    @BeforeEach
    void setUp() {
        service = new RecoveryEligibilityService(ports);
        stubEligible();
    }

    // ==================================================================
    // happy path
    // ==================================================================

    @Test
    @DisplayName("happy path：waiting_input 边界且全部条件满足 → ELIGIBLE")
    void happyPathWaitingInputBoundary() {
        RecoveryDecision decision = evaluate();

        assertTrue(decision.allowed());
        assertEquals(RecoveryEligibilityService.ELIGIBLE, decision.reasonCode());
        assertEquals(POLICY, decision.policy());
        assertEquals(SOURCE_RUN, decision.evidence().get("sourceRunId"));
        assertEquals("waiting_input", decision.evidence().get("taskStatus"));
        assertEquals(1, decision.evidence().get("interrupts"));
        assertEquals(0, decision.evidence().get("activeRunCount"));
    }

    @Test
    @DisplayName("happy path：clean 边界也允许（设计 §8.3 第 2 条）")
    void happyPathCleanBoundary() {
        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 1,
                        RecoveryEligibilityPorts.BOUNDARY_CLEAN, false, false));

        RecoveryDecision decision = evaluate();

        assertTrue(decision.allowed());
        assertEquals("clean", decision.evidence().get("boundary"));
    }

    @Test
    @DisplayName("结果不生成 target_run_id（执行层后续生成）")
    void decisionHasNoTargetRunId() {
        List<String> componentNames = Arrays.stream(RecoveryDecision.class.getRecordComponents())
                .map(component -> component.getName())
                .collect(Collectors.toList());

        assertFalse(componentNames.contains("targetRunId"));
        assertEquals(List.of("allowed", "reasonCode", "policy", "evidence"), componentNames);
    }

    // ==================================================================
    // 1. 任务
    // ==================================================================

    @Test
    @DisplayName("TASK_NOT_FOUND：任务不存在或已软删")
    void taskNotFoundOrDeleted() {
        when(ports.loadTask(TASK_ID)).thenReturn(null);
        assertEquals(RecoveryEligibilityService.TASK_NOT_FOUND, evaluate().reasonCode());

        when(ports.loadTask(TASK_ID)).thenReturn(
                new TaskSnapshot(TASK_ID, "waiting_input", USER_ID, AGENT_ID, true, NOW));
        assertEquals(RecoveryEligibilityService.TASK_NOT_FOUND, evaluate().reasonCode());
    }

    @Test
    @DisplayName("TASK_NOT_FOUND：非法 task_id 不触达任何端口")
    void invalidTaskIdDoesNotCallPorts() {
        RecoveryDecision decision = service.evaluate(0, SOURCE_RUN, REASON, POLICY);

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.TASK_NOT_FOUND, decision.reasonCode());
        verifyNoInteractions(ports);
    }

    @Test
    @DisplayName("TASK_NOT_WAITING_INPUT：任务仍在 executing")
    void taskNotWaitingInput() {
        when(ports.loadTask(TASK_ID)).thenReturn(
                new TaskSnapshot(TASK_ID, "executing", USER_ID, AGENT_ID, false, NOW));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.TASK_NOT_WAITING_INPUT, decision.reasonCode());
        assertEquals("executing", decision.evidence().get("taskStatus"));
    }

    // ==================================================================
    // 2. 源 run
    // ==================================================================

    @Test
    @DisplayName("SOURCE_RUN_NOT_FOUND：源 run 不在该任务的 run 列表")
    void sourceRunNotFound() {
        when(ports.listRuns(TASK_ID)).thenReturn(List.of(
                new RunSnapshot(OTHER_RUN, "ended", "completed", NOW.minusMinutes(5))));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.SOURCE_RUN_NOT_FOUND, decision.reasonCode());
    }

    @Test
    @DisplayName("SOURCE_RUN_NOT_FOUND：source_run_id 为空")
    void sourceRunIdBlank() {
        RecoveryDecision decision = service.evaluate(TASK_ID, "  ", REASON, POLICY);

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.SOURCE_RUN_NOT_FOUND, decision.reasonCode());
    }

    @Test
    @DisplayName("SOURCE_RUN_NOT_ENDED：源 run 仍在 running")
    void sourceRunNotEnded() {
        when(ports.listRuns(TASK_ID)).thenReturn(List.of(
                new RunSnapshot(SOURCE_RUN, "running", null, null),
                new RunSnapshot(OTHER_RUN, "ended", "error", NOW.minusMinutes(5))));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.SOURCE_RUN_NOT_ENDED, decision.reasonCode());
        assertEquals("running", decision.evidence().get("sourceRunState"));
    }

    // ==================================================================
    // 3. active run
    // ==================================================================

    @Test
    @DisplayName("ACTIVE_RUN_EXISTS：除源 run 外仍有 pending/running run")
    void activeRunExists() {
        when(ports.listRuns(TASK_ID)).thenReturn(List.of(
                new RunSnapshot(SOURCE_RUN, "ended", "error", NOW.minusMinutes(5)),
                new RunSnapshot(OTHER_RUN, "pending", null, null),
                new RunSnapshot("33333333-3333-4333-8333-333333333333", "running", null, null)));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.ACTIVE_RUN_EXISTS, decision.reasonCode());
        assertEquals(2, decision.evidence().get("activeRunCount"));
    }

    // ==================================================================
    // 4. Mandate
    // ==================================================================

    @Test
    @DisplayName("MANDATE_REVOKED：Mandate 缺失或已撤销")
    void mandateRevoked() {
        when(ports.loadMandate(TASK_ID)).thenReturn(null);
        assertEquals(RecoveryEligibilityService.MANDATE_REVOKED, evaluate().reasonCode());

        when(ports.loadMandate(TASK_ID)).thenReturn(
                new MandateSnapshot(false, NOW.minusHours(1)));
        assertEquals(RecoveryEligibilityService.MANDATE_REVOKED, evaluate().reasonCode());

        // active=true 但 revokedAt 非空属于不一致快照，同样 fail-closed。
        when(ports.loadMandate(TASK_ID)).thenReturn(
                new MandateSnapshot(true, NOW.minusHours(1)));
        assertEquals(RecoveryEligibilityService.MANDATE_REVOKED, evaluate().reasonCode());
    }

    // ==================================================================
    // 5. checkpoint
    // ==================================================================

    @Test
    @DisplayName("CHECKPOINT_NOT_SINGLE_INTERRUPT：中断数为 0 或 2")
    void checkpointInterruptsNotSingle() {
        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 0,
                        RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT, false, false));
        assertEquals(RecoveryEligibilityService.CHECKPOINT_NOT_SINGLE_INTERRUPT,
                evaluate().reasonCode());

        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 2,
                        RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT, false, false));
        assertEquals(RecoveryEligibilityService.CHECKPOINT_NOT_SINGLE_INTERRUPT,
                evaluate().reasonCode());
    }

    @Test
    @DisplayName("CHECKPOINT_DIRTY：缺 checkpoint、状态非 waiting_input、边界 dirty/unknown")
    void checkpointDirty() {
        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(null);
        assertEquals(RecoveryEligibilityService.CHECKPOINT_DIRTY, evaluate().reasonCode());

        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("executing", 1,
                        RecoveryEligibilityPorts.BOUNDARY_CLEAN, false, false));
        assertEquals(RecoveryEligibilityService.CHECKPOINT_DIRTY, evaluate().reasonCode());

        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 1,
                        RecoveryEligibilityPorts.BOUNDARY_DIRTY, false, false));
        assertEquals(RecoveryEligibilityService.CHECKPOINT_DIRTY, evaluate().reasonCode());

        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 1,
                        RecoveryEligibilityPorts.BOUNDARY_UNKNOWN, false, false));
        assertEquals(RecoveryEligibilityService.CHECKPOINT_DIRTY, evaluate().reasonCode());
    }

    // ==================================================================
    // 6. 工具终态
    // ==================================================================

    @Test
    @DisplayName("TOOLS_NOT_TERMINAL：unknown 工具或未完成非幂等写")
    void toolsNotTerminal() {
        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 1,
                        RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT, true, false));
        assertEquals(RecoveryEligibilityService.TOOLS_NOT_TERMINAL, evaluate().reasonCode());

        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 1,
                        RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT, false, true));
        assertEquals(RecoveryEligibilityService.TOOLS_NOT_TERMINAL, evaluate().reasonCode());
    }

    // ==================================================================
    // 7. 恢复历史
    // ==================================================================

    @Test
    @DisplayName("RECOVERY_ALREADY_ATTEMPTED：同源已恢复、同原因已满 1 次、历史不可读")
    void recoveryAlreadyAttempted() {
        when(ports.loadHistory(TASK_ID, SOURCE_RUN, REASON)).thenReturn(
                new RecoveryHistory(true, 0));
        assertEquals(RecoveryEligibilityService.RECOVERY_ALREADY_ATTEMPTED,
                evaluate().reasonCode());

        when(ports.loadHistory(TASK_ID, SOURCE_RUN, REASON)).thenReturn(
                new RecoveryHistory(false, 1));
        assertEquals(RecoveryEligibilityService.RECOVERY_ALREADY_ATTEMPTED,
                evaluate().reasonCode());

        when(ports.loadHistory(TASK_ID, SOURCE_RUN, REASON)).thenReturn(
                new RecoveryHistory(false, 5));
        assertEquals(RecoveryEligibilityService.RECOVERY_ALREADY_ATTEMPTED,
                evaluate().reasonCode());

        when(ports.loadHistory(TASK_ID, SOURCE_RUN, REASON)).thenReturn(null);
        RecoveryDecision unknownHistory = evaluate();
        assertEquals(RecoveryEligibilityService.RECOVERY_ALREADY_ATTEMPTED,
                unknownHistory.reasonCode());
        assertEquals(false, unknownHistory.evidence().get("historyKnown"));
    }

    // ==================================================================
    // 8. 策略白名单
    // ==================================================================

    @Test
    @DisplayName("POLICY_NOT_ALLOWED：等待输入以外的策略（含空策略）")
    void policyNotAllowed() {
        assertEquals(RecoveryEligibilityService.POLICY_NOT_ALLOWED,
                service.evaluate(TASK_ID, SOURCE_RUN, REASON, "executing_clean_boundary").reasonCode());

        RecoveryDecision nullPolicy = service.evaluate(TASK_ID, SOURCE_RUN, REASON, null);
        assertFalse(nullPolicy.allowed());
        assertEquals(RecoveryEligibilityService.POLICY_NOT_ALLOWED, nullPolicy.reasonCode());
        assertNull(nullPolicy.policy());
    }

    // ==================================================================
    // H3-04 副作用阻塞
    // ==================================================================

    @Test
    @DisplayName("UNKNOWN_JOB：unknown Harness Job 阻断恢复")
    void unknownJobBlocks() {
        when(ports.loadSideEffects(TASK_ID)).thenReturn(
                new SideEffectSnapshot(1, 0, 0, 0, 0));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.UNKNOWN_JOB, decision.reasonCode());
        assertEquals(1, decision.evidence().get("unknownJobs"));
    }

    @Test
    @DisplayName("JOB_NOT_TERMINAL：未终态 Job 阻断恢复")
    void nonTerminalJobBlocks() {
        when(ports.loadSideEffects(TASK_ID)).thenReturn(
                new SideEffectSnapshot(0, 2, 0, 0, 0));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.JOB_NOT_TERMINAL, decision.reasonCode());
        assertEquals(2, decision.evidence().get("nonTerminalJobs"));
    }

    @Test
    @DisplayName("TOOLS_NOT_TERMINAL：unknown/未终态工具账本阻断恢复")
    void unknownOrNonTerminalToolBlocks() {
        when(ports.loadSideEffects(TASK_ID)).thenReturn(
                new SideEffectSnapshot(0, 0, 1, 0, 0));
        assertEquals(RecoveryEligibilityService.TOOLS_NOT_TERMINAL, evaluate().reasonCode());

        when(ports.loadSideEffects(TASK_ID)).thenReturn(
                new SideEffectSnapshot(0, 0, 0, 1, 0));
        assertEquals(RecoveryEligibilityService.TOOLS_NOT_TERMINAL, evaluate().reasonCode());
    }

    @Test
    @DisplayName("PENDING_APPROVAL：未消费高风险审批阻断恢复")
    void pendingApprovalBlocks() {
        when(ports.loadSideEffects(TASK_ID)).thenReturn(
                new SideEffectSnapshot(0, 0, 0, 0, 1));

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.PENDING_APPROVAL,
                decision.reasonCode());
        assertEquals(1, decision.evidence().get("pendingApprovals"));
    }

    @Test
    @DisplayName("SIDE_EFFECTS_UNKNOWN：阻塞快照不可读时 fail-closed")
    void sideEffectsUnreadableFailsClosed() {
        when(ports.loadSideEffects(TASK_ID)).thenReturn(null);

        RecoveryDecision decision = evaluate();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.SIDE_EFFECTS_UNKNOWN,
                decision.reasonCode());
        assertEquals(false, decision.evidence().get("sideEffectsKnown"));
    }

    // ==================================================================
    // evidence 脱敏 / 确定性
    // ==================================================================

    @Test
    @DisplayName("evidence 脱敏：恶意正文/密钥折叠为 other，reason 不进入 evidence")
    void evidenceContainsNoBodiesOrSecrets() {
        String bodyMarker = "SECRET_BODY_正文";
        when(ports.loadTask(TASK_ID)).thenReturn(
                new TaskSnapshot(TASK_ID, "waiting_input " + bodyMarker, USER_ID, AGENT_ID,
                        false, NOW));
        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input " + bodyMarker, 1,
                        "dirty " + bodyMarker, false, false));

        RecoveryDecision decision = service.evaluate(TASK_ID, SOURCE_RUN,
                "reason " + bodyMarker, POLICY);
        String projected = decision.evidence().toString();

        assertFalse(decision.allowed());
        assertEquals(RecoveryEligibilityService.TASK_NOT_WAITING_INPUT, decision.reasonCode());
        assertFalse(projected.contains(bodyMarker));
        assertFalse(projected.contains("正文"));
        assertFalse(projected.contains("SECRET"));

        // 重置任务快照，验证 checkpoint 字段的脱敏折叠。
        when(ports.loadTask(TASK_ID)).thenReturn(
                new TaskSnapshot(TASK_ID, "waiting_input", USER_ID, AGENT_ID, false, NOW));
        RecoveryDecision checkpointDirty = service.evaluate(TASK_ID, SOURCE_RUN,
                "reason " + bodyMarker, POLICY);
        assertEquals(RecoveryEligibilityService.CHECKPOINT_DIRTY, checkpointDirty.reasonCode());
        String checkpointEvidence = checkpointDirty.evidence().toString();
        assertFalse(checkpointEvidence.contains(bodyMarker));
        assertFalse(checkpointEvidence.contains("reason"));
        assertEquals("other", checkpointDirty.evidence().get("checkpointState"));
        assertEquals("other", checkpointDirty.evidence().get("boundary"));
    }

    @Test
    @DisplayName("evidence 值只含短枚举/计数/布尔/UUID run_id")
    void evidenceValuesAreShortAndTyped() {
        RecoveryDecision decision = evaluate();

        for (Map.Entry<String, Object> entry : decision.evidence().entrySet()) {
            Object value = entry.getValue();
            assertTrue(value instanceof String || value instanceof Integer
                    || value instanceof Boolean || value instanceof Long,
                    entry.getKey() + " -> " + value);
            if (value instanceof String text) {
                assertTrue(text.length() <= 64, entry.getKey() + " too long");
            }
        }
        assertTrue(decision.evidence().values().contains(SOURCE_RUN));
    }

    @Test
    @DisplayName("确定性：相同快照重复调用结果完全一致")
    void deterministicRepeatedEvaluation() {
        RecoveryDecision first = evaluate();
        RecoveryDecision second = evaluate();

        assertEquals(first, second);
        assertEquals(first.evidence(), second.evidence());
        assertEquals(first.reasonCode(), second.reasonCode());
    }

    // ==================================================================
    // fixtures
    // ==================================================================

    private RecoveryDecision evaluate() {
        return service.evaluate(TASK_ID, SOURCE_RUN, REASON, POLICY);
    }

    private void stubEligible() {
        when(ports.loadTask(TASK_ID)).thenReturn(
                new TaskSnapshot(TASK_ID, "waiting_input", USER_ID, AGENT_ID, false, NOW));
        when(ports.listRuns(TASK_ID)).thenReturn(List.of(
                new RunSnapshot(SOURCE_RUN, "ended", "error", NOW.minusMinutes(5)),
                new RunSnapshot(OTHER_RUN, "ended", "completed", NOW.minusMinutes(20))));
        when(ports.loadMandate(TASK_ID)).thenReturn(new MandateSnapshot(true, null));
        when(ports.loadCheckpoint(SOURCE_RUN)).thenReturn(
                new CheckpointSnapshot("waiting_input", 1,
                        RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT, false, false));
        when(ports.loadSideEffects(TASK_ID)).thenReturn(
                new SideEffectSnapshot(0, 0, 0, 0, 0));
        when(ports.loadHistory(TASK_ID, SOURCE_RUN, REASON)).thenReturn(
                new RecoveryHistory(false, 0));
    }
}