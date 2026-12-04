package com.verbot.autonomy.scheduler.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxAckRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxListData;
import com.verbot.autonomy.inbox.service.AutonomyInboxException;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.loop.GoalLoopCoordinator;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.service.AutonomyOutboxService;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.eval.AutonomyPolicyEvaluator;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.autonomy.scheduler.mapper.AutonomySchedulerMapper;
import com.verbot.autonomy.trigger.service.AutonomyTaskLauncher;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * 调度器单测（K-S）：开关关闭零调用、EXECUTE/PROPOSE/DROP/DEFER 落地、提案幂等、
 * proposal 事件跳过、单条异常隔离、claim 冲突跳过。
 *
 * <p>服务/Mapper 用 Mockito，策略评估器用真实纯函数实现。</p>
 */
class AutonomySchedulerTest {

    private static final long USER = 1L;

    private static final long GOAL_ID = 10L;

    private static final String DEDUPE = "a".repeat(64);

    private static final DateTimeFormatter HH_MM = DateTimeFormatter.ofPattern("HH:mm");

    private AutonomyProperties properties;

    private AutonomyInboxService inboxService;

    private AutonomyOutboxService outboxService;

    private AutonomyPolicyService policyService;

    private AgentGoalMapper goalMapper;

    private AutonomySchedulerMapper schedulerMapper;

    private AutonomyTaskLauncher taskLauncher;

    private AutonomyScheduler scheduler;

    private final ObjectMapper objectMapper = new ObjectMapper();

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        properties.setEnabled(true);
        properties.getScheduler().setEnabled(true);
        properties.getInbox().setClaimLimit(20);
        properties.getInbox().setLeaseSeconds(60);
        inboxService = mock(AutonomyInboxService.class);
        outboxService = mock(AutonomyOutboxService.class);
        policyService = mock(AutonomyPolicyService.class);
        goalMapper = mock(AgentGoalMapper.class);
        schedulerMapper = mock(AutonomySchedulerMapper.class);
        taskLauncher = mock(AutonomyTaskLauncher.class);
        scheduler = new AutonomyScheduler(properties, inboxService, outboxService,
                policyService, goalMapper, schedulerMapper,
                new AutonomyPolicyEvaluator(properties), objectMapper, taskLauncher);
    }

    // ==================================================================
    // 开关关闭
    // ==================================================================

    @Test
    @DisplayName("autonomy.enabled=false：runOnce 零副作用、零依赖调用")
    void autonomyDisabledIsZeroSideEffect() {
        properties.setEnabled(false);
        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertTrue(summary.disabled());
        assertEquals(0, summary.scanned());
        verifyNoInteractions(inboxService, outboxService, policyService, goalMapper,
                schedulerMapper);
    }

    @Test
    @DisplayName("scheduler.enabled=false：runOnce 零副作用、零依赖调用")
    void schedulerDisabledIsZeroSideEffect() {
        properties.getScheduler().setEnabled(false);
        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertTrue(summary.disabled());
        verifyNoInteractions(inboxService, outboxService, policyService, goalMapper,
                schedulerMapper);
    }

    // ==================================================================
    // 动作落地
    // ==================================================================

    @Test
    @DisplayName("EXECUTE：入队 outbox（channel=inbox，复用 inbox dedupe_key）并 ack done")
    void executeEnqueuesOutboxAndAcksDone() {
        InternalAutonomyInboxItem due = event(1L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(1L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(1, summary.executed());
        ArgumentCaptor<InternalAutonomyOutboxMessageRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyOutboxMessageRequest.class);
        verify(outboxService).createMessage(captor.capture());
        assertEquals("inbox", captor.getValue().getChannel());
        assertEquals(DEDUPE, captor.getValue().getDedupeKey());
        assertEquals(USER, captor.getValue().getUserId());
        assertTrue(captor.getValue().getTitle().contains("测试目标"));
        assertTrue(captor.getValue().getBody().contains("首切片"));
        verifyAck("done");
        verify(inboxService, never()).createEvent(any());
        verifyNoInteractions(taskLauncher);
    }

    // ==================================================================
    // K2-TRIGGER：execution.enabled
    // ==================================================================

    @Test
    @DisplayName("execution 开启且 launched：ack done + outbox 关联 task_id，不生成提案")
    void executionEnabledLaunchedCreatesTaskNotice() {
        properties.getExecution().setEnabled(true);
        InternalAutonomyInboxItem due = event(11L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(11L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());
        when(taskLauncher.launch(any())).thenReturn(
                new AutonomyTaskLauncher.LaunchResult(true, 77L, "created", null));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.executed());
        assertEquals(0, summary.proposed());
        ArgumentCaptor<InternalAutonomyOutboxMessageRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyOutboxMessageRequest.class);
        verify(outboxService).createMessage(captor.capture());
        InternalAutonomyOutboxMessageRequest message = captor.getValue();
        assertEquals(Long.valueOf(77L), message.getRelatedTaskId());
        assertTrue(message.getBody().contains("#77"));
        assertEquals(DEDUPE, message.getDedupeKey());
        verify(inboxService, never()).createEvent(any());
        verifyAck("done");
    }

    @Test
    @DisplayName("execution.shadow：所有 EXECUTE 只提案，不建任务（零 token）")
    void executionShadowNeverLaunchesTask() {
        properties.getExecution().setEnabled(true);
        properties.getExecution().setShadow(true);
        InternalAutonomyInboxItem due = event(14L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(14L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals(0, summary.executed());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        assertEquals("execution_shadow", captor.getValue().getPayloadJson().get("reason_code"));
        verifyNoInteractions(taskLauncher, outboxService);
        verifyAck("done");
    }

    @Test
    @DisplayName("AA-19：L3 中风险默认被灰度闸门降级 PROPOSE，不调用启动器")
    void l3MediumRiskBlockedByDefault() {
        properties.getExecution().setEnabled(true);
        ReflectionTestUtils.setField(scheduler, "l3RolloutGate",
                new com.verbot.autonomy.l3.service.L3RolloutGate(properties));
        InternalAutonomyInboxItem due = event(13L, Map.of("risk", "medium", "tool", "file_write"));
        stubList(due);
        stubClaim(13L, due);
        stubGoal("active", "L3");
        stubPolicy(true, "L3", null, noDnd());

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals(0, summary.executed());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        assertEquals("l3_rollout_disabled", captor.getValue().getPayloadJson().get("reason_code"));
        verifyNoInteractions(taskLauncher, outboxService);
        verifyAck("done");
    }

    @Test
    @DisplayName("execution 开启但不可执行：降级 PROPOSE，payload 记录 launch_reason，ack done")
    void executionEnabledNotExecutableDowngradesToProposal() {
        properties.getExecution().setEnabled(true);
        InternalAutonomyInboxItem due = event(12L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(12L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());
        when(taskLauncher.launch(any())).thenReturn(
                AutonomyTaskLauncher.LaunchResult.notExecutable("no_agent"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals(0, summary.executed());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        InternalAutonomyInboxEventRequest proposal = captor.getValue();
        assertEquals("proposal", proposal.getEventType());
        assertEquals("execution_no_agent", proposal.getPayloadJson().get("reason_code"));
        assertEquals("no_agent", proposal.getPayloadJson().get("launch_reason"));
        verify(outboxService, never()).createMessage(any());
        verifyAck("done");
    }

    @Test
    @DisplayName("execution 开启但启动失败：降级 PROPOSE 并记录 launch_error")
    void executionEnabledLaunchFailedDowngradesWithError() {
        properties.getExecution().setEnabled(true);
        InternalAutonomyInboxItem due = event(13L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(13L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());
        when(taskLauncher.launch(any())).thenReturn(AutonomyTaskLauncher.LaunchResult
                .failedTask(77L, "launch_failed", "RuntimeException: dispatch boom"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        assertEquals("execution_launch_failed",
                captor.getValue().getPayloadJson().get("reason_code"));
        assertEquals("RuntimeException: dispatch boom",
                captor.getValue().getPayloadJson().get("launch_error"));
        assertEquals(77L, ((Number) captor.getValue().getPayloadJson().get("task_id")).longValue());
        verifyAck("done");
    }

    @Test
    @DisplayName("execution 开启且启动器抛异常：兜底降级 PROPOSE，不 ack failed")
    void executionEnabledLauncherExceptionDowngrades() {
        properties.getExecution().setEnabled(true);
        InternalAutonomyInboxItem due = event(14L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(14L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());
        when(taskLauncher.launch(any())).thenThrow(new IllegalStateException("mapper boom"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals(0, summary.failed());
        verifyAck("done");
    }

    @Test
    @DisplayName("execution 开启：同 goal 已有 pending 提案时降级按幂等处理，不新增")
    void executionDowngradeIsIdempotentPerGoal() {
        properties.getExecution().setEnabled(true);
        InternalAutonomyInboxItem due = event(15L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(15L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());
        when(taskLauncher.launch(any())).thenReturn(
                AutonomyTaskLauncher.LaunchResult.notExecutable("execution_disabled"));
        when(inboxService.createEvent(any())).thenThrow(AutonomyInboxException
                .conflict("AUTONOMY_INBOX_PROPOSAL_PENDING", "已有待审核提案"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals(0, summary.failed());
        verifyAck("done");
    }

    @Test
    @DisplayName("PROPOSE：生成 proposal（source=scheduler/source_id=inbox:{id}）并 ack done")
    void proposeCreatesProposalAndAcksDone() {
        InternalAutonomyInboxItem due = event(2L, Map.of("risk", "high",
                "summary", "需要用户审批的动作"));
        stubList(due);
        stubClaim(2L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        InternalAutonomyInboxEventRequest request = captor.getValue();
        assertEquals("proposal", request.getEventType());
        assertEquals("scheduler", request.getSource());
        assertEquals("inbox:2", request.getSourceId());
        assertEquals(GOAL_ID, request.getGoalId());
        assertEquals("high", request.getPayloadJson().get("risk"));
        assertEquals("需要用户审批的动作", request.getPayloadJson().get("summary"));
        verifyAck("done");
        verify(outboxService, never()).createMessage(any());
    }

    @Test
    @DisplayName("同 goal 已有 pending 提案：按幂等成功 ack done，不抛异常")
    void proposalPendingIsIdempotent() {
        InternalAutonomyInboxItem due = event(3L, Map.of("risk", "high"));
        stubList(due);
        stubClaim(3L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, noDnd());
        when(inboxService.createEvent(any())).thenThrow(AutonomyInboxException
                .conflict("AUTONOMY_INBOX_PROPOSAL_PENDING", "已有待审核提案"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals(0, summary.failed());
        verifyAck("done");
    }

    @Test
    @DisplayName("proposal 事件不 claim、不重复生成提案")
    void proposalEventsAreSkipped() {
        InternalAutonomyInboxItem proposal = new InternalAutonomyInboxItem(4L, USER,
                GOAL_ID, "proposal", "python", "p-1", Map.of("summary", "x"),
                DEDUPE, "pending", LocalDateTime.now(), null, null, 0, null,
                LocalDateTime.now(), LocalDateTime.now(), null);
        stubList(proposal);

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(1, summary.skipped());
        verify(inboxService, never()).claim(anyString(), any());
        verify(inboxService, never()).createEvent(any());
        verify(inboxService, never()).ack(anyString(), any());
    }

    @Test
    @DisplayName("DROP：目标 paused 时 ack dropped，不生成提案/通知")
    void dropInactiveGoalAcksDropped() {
        InternalAutonomyInboxItem due = event(5L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(5L, due);
        stubGoal("paused", "L2");
        stubPolicy(true, "L2", null, noDnd());

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.dropped());
        verifyAck("dropped");
        verify(inboxService, never()).createEvent(any());
        verify(outboxService, never()).createMessage(any());
    }

    @Test
    @DisplayName("DEFER：DND 中保留 pending，释放租约并推进 available_at，不 ack")
    void deferDuringDndKeepsPending() {
        LocalDateTime now = LocalDateTime.now();
        Map<String, Object> dnd = Map.of(
                "start", now.minusHours(1).format(HH_MM),
                "end", now.plusHours(1).format(HH_MM));
        InternalAutonomyInboxItem due = event(6L, Map.of("risk", "low"));
        stubList(due);
        stubClaim(6L, due);
        stubGoal("active", "L2");
        stubPolicy(true, "L2", null, dnd);
        when(schedulerMapper.releaseForDefer(eq(6L), anyString(), any(), anyString(), any()))
                .thenReturn(1);

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.deferred());
        ArgumentCaptor<LocalDateTime> until = ArgumentCaptor.forClass(LocalDateTime.class);
        ArgumentCaptor<String> note = ArgumentCaptor.forClass(String.class);
        verify(schedulerMapper).releaseForDefer(eq(6L), anyString(), until.capture(),
                note.capture(), any());
        assertTrue(until.getValue().isAfter(now));
        assertEquals("deferred:dnd", note.getValue());
        verify(inboxService, never()).ack(anyString(), any());
        verify(outboxService, never()).createMessage(any());
    }

    // ==================================================================
    // 异常隔离 / claim 冲突
    // ==================================================================

    @Test
    @DisplayName("单条异常隔离：第一条 ack failed，第二条照常执行")
    void exceptionIsIsolatedPerEvent() {
        InternalAutonomyInboxItem first = event(7L, Map.of("risk", "low"));
        InternalAutonomyInboxItem second = event(8L, Map.of("risk", "low"));
        stubList(first, second);
        stubClaim(7L, first);
        stubClaim(8L, second);
        stubGoal("active", "L2");
        when(policyService.get(USER))
                .thenThrow(new IllegalStateException("policy read boom"))
                .thenReturn(policy(true, "L2", null, noDnd()));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(2, summary.scanned());
        assertEquals(1, summary.failed());
        assertEquals(1, summary.executed());
        ArgumentCaptor<InternalAutonomyInboxAckRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxAckRequest.class);
        verify(inboxService, times(2)).ack(anyString(), captor.capture());
        List<String> outcomes = captor.getAllValues().stream()
                .map(InternalAutonomyInboxAckRequest::getOutcome).toList();
        assertTrue(outcomes.contains("failed"));
        assertTrue(outcomes.contains("done"));
    }

    @Test
    @DisplayName("claim 冲突（租约被占用）：跳过且不评估、不 ack")
    void claimConflictIsSkipped() {
        InternalAutonomyInboxItem due = event(9L, Map.of("risk", "low"));
        stubList(due);
        when(inboxService.claim(eq("9"), any())).thenThrow(AutonomyInboxException
                .conflict("AUTONOMY_INBOX_LEASE_HELD", "租约被占用"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.skipped());
        assertEquals(0, summary.failed());
        verifyNoInteractions(policyService, goalMapper, schedulerMapper);
        verify(inboxService, never()).ack(anyString(), any());
    }

    // ==================================================================
    // K2-LOOP
    // ==================================================================

    @Test
    @DisplayName("task_done 循环 CONTINUE：只 ack done，不重复建任务或发提案")
    void loopContinueAcksWithoutLaunchingTask() {
        properties.getLoop().setEnabled(true);
        GoalLoopCoordinator coordinator = org.mockito.Mockito.mock(GoalLoopCoordinator.class);
        ReflectionTestUtils.setField(scheduler, "goalLoopCoordinator", coordinator);
        InternalAutonomyInboxItem due = taskDoneEvent(21L);
        stubList(due);
        stubClaim(21L, due);
        stubGoal("active", "L3");
        when(coordinator.reflect(any(), any(), any())).thenReturn(
                new GoalLoopCoordinator.Decision(GoalLoopCoordinator.Action.CONTINUE,
                        "bounded_continue", LocalDateTime.now().plusMinutes(5)));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.executed());
        assertEquals(0, summary.proposed());
        verifyAck("done");
        verifyNoInteractions(taskLauncher, outboxService);
        verify(inboxService, never()).createEvent(any());
    }

    @Test
    @DisplayName("task_done 循环 PROPOSE：生成 loop_* 提案并 ack done")
    void loopProposeCreatesProposal() {
        properties.getLoop().setEnabled(true);
        GoalLoopCoordinator coordinator = org.mockito.Mockito.mock(GoalLoopCoordinator.class);
        ReflectionTestUtils.setField(scheduler, "goalLoopCoordinator", coordinator);
        InternalAutonomyInboxItem due = taskDoneEvent(22L);
        stubList(due);
        stubClaim(22L, due);
        stubGoal("active", "L3");
        when(coordinator.reflect(any(), any(), any())).thenReturn(
                GoalLoopCoordinator.Decision.of(GoalLoopCoordinator.Action.PROPOSE, "no_progress"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        assertEquals("loop_no_progress", captor.getValue().getPayloadJson().get("reason_code"));
        verifyAck("done");
    }

    // ==================================================================
    // 辅助
    // ==================================================================

    private void stubList(InternalAutonomyInboxItem... events) {
        when(inboxService.listInternal(any(), any(), any()))
                .thenReturn(new InternalAutonomyInboxListData(List.of(events), null));
    }

    private void stubClaim(long id, InternalAutonomyInboxItem event) {
        when(inboxService.claim(eq(String.valueOf(id)), any())).thenReturn(event);
    }

    private void stubGoal(String status, String level) {
        AgentGoal goal = new AgentGoal();
        goal.setId(GOAL_ID);
        goal.setUserId(USER);
        goal.setStatus(status);
        goal.setAutonomyLevel(level);
        goal.setTitle("测试目标");
        when(goalMapper.selectOwned(GOAL_ID, USER)).thenReturn(goal);
    }

    private void stubPolicy(boolean enabled, String level, Map<String, Object> budget,
                            Map<String, Object> dnd) {
        when(policyService.get(USER)).thenReturn(policy(enabled, level, budget, dnd));
    }

    private static AutonomyPolicyView policy(boolean enabled, String level,
                                             Map<String, Object> budget,
                                             Map<String, Object> dnd) {
        return new AutonomyPolicyView(1L, "user", null, level, null, budget, dnd,
                enabled, 1, LocalDateTime.now(), LocalDateTime.now());
    }

    private static Map<String, Object> noDnd() {
        return Map.of("start", "00:00", "end", "00:00");
    }

    private static InternalAutonomyInboxItem event(long id, Map<String, Object> payload) {
        LocalDateTime now = LocalDateTime.now();
        return new InternalAutonomyInboxItem(id, USER, GOAL_ID, "memory_due", "python",
                "src-" + id, payload, DEDUPE, "pending", now, null, null, 0, null,
                now, now, null);
    }

    private static InternalAutonomyInboxItem taskDoneEvent(long id) {
        LocalDateTime now = LocalDateTime.now();
        return new InternalAutonomyInboxItem(id, USER, GOAL_ID, "task_done", "task",
                "task:55:run:r-1:done",
                Map.of("task_id", 55L, "run_id", "r-1", "task_status", "done", "goal_id", GOAL_ID),
                DEDUPE, "pending", now, null, null, 0, null, now, now, null);
    }

    private void verifyAck(String outcome) {
        ArgumentCaptor<InternalAutonomyInboxAckRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxAckRequest.class);
        verify(inboxService).ack(anyString(), captor.capture());
        assertEquals(outcome, captor.getValue().getOutcome());
        assertNotNull(captor.getValue().getClaimedBy());
        assertFalse(captor.getValue().getClaimedBy().isBlank());
    }
}