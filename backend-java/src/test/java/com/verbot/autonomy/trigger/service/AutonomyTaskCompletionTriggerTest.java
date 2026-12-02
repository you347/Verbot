package com.verbot.autonomy.trigger.service;

import com.verbot.autonomy.goal.achieved.GoalAchievedService;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.trigger.dto.AutonomyTriggerSummary;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * 任务终态触发器单测（K2-TRIGGER）：开关关闭零副作用、终态任务写 task_done、
 * 无 goal 跳过、dedupe 重复返回已有、跨用户隔离、单条异常隔离。
 *
 * <p>inbox service 以 Mockito 模拟其 {@code dedupe_key} 唯一语义（同键第二次返回
 * {@code deduplicated=true}），用于验证触发器传入的 event_type/source/source_id
 * 能拼出契约要求的去重键：{@code sha256(task_done|task|task:{id}:run:{run}:{status}|user)}。</p>
 */
class AutonomyTaskCompletionTriggerTest {

    private static final long USER = 7L;

    private static final long OTHER_USER = 8L;

    private static final long TASK = 101L;

    private static final long GOAL = 55L;

    private static final String RUN = "r-1";

    private AutonomyProperties properties;

    private AutonomyTriggerMapper triggerMapper;

    private AutonomyInboxService inboxService;

    private GoalAchievedService goalAchievedService;

    private TaskCompletionTrigger trigger;

    private final Set<String> seenDedupeKeys = new HashSet<>();

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        properties.setEnabled(true);
        triggerMapper = mock(AutonomyTriggerMapper.class);
        inboxService = mock(AutonomyInboxService.class);
        goalAchievedService = mock(GoalAchievedService.class);
        trigger = new TaskCompletionTrigger(properties, triggerMapper, inboxService,
                goalAchievedService);
        seenDedupeKeys.clear();
        when(inboxService.createEvent(any())).thenAnswer(invocation ->
                dedupe(invocation.getArgument(0)));
    }

    @Test
    @DisplayName("autonomy.enabled=false：runOnce 零副作用、零依赖调用")
    void disabledIsZeroSideEffect() {
        properties.setEnabled(false);

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertTrue(summary.disabled());
        assertEquals(0, summary.scanned());
        verifyNoInteractions(triggerMapper, inboxService, goalAchievedService);
    }

    @Test
    @DisplayName("P2-01 evaluator 默认关闭：done 行不调用达成服务（零行为变化）")
    void evaluatorDisabledDoesNotConsiderAchievement() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(row(TASK, USER, "done", RUN, GOAL, LocalDateTime.now())));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(1, summary.created());
        verifyNoInteractions(goalAchievedService);
    }

    @Test
    @DisplayName("P2-01 evaluator 开启：done 行调用一次达成判定，error 行不调用")
    void evaluatorEnabledConsidersOnlyDoneRows() {
        properties.getGoal().getAchievedEvaluator().setEnabled(true);
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(
                        row(TASK, USER, "done", RUN, GOAL, LocalDateTime.now()),
                        row(TASK + 1, USER, "error", "r-2", GOAL, LocalDateTime.now())));

        trigger.runOnce();

        verify(goalAchievedService).consider(USER, GOAL, TASK, RUN);
        verify(goalAchievedService, never()).consider(USER, GOAL, TASK + 1, "r-2");
    }

    @Test
    @DisplayName("P2-01 达成判定异常按条隔离：不影响 task_done 计数与后续行")
    void achievementFailureIsIsolated() {
        properties.getGoal().getAchievedEvaluator().setEnabled(true);
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(
                        row(TASK, USER, "done", RUN, GOAL, LocalDateTime.now()),
                        row(TASK + 1, USER, "done", "r-2", GOAL, LocalDateTime.now())));
        when(goalAchievedService.consider(USER, GOAL, TASK, RUN))
                .thenThrow(new IllegalStateException("evaluator boom"));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.created());
        assertEquals(0, summary.failed());
        verify(goalAchievedService).consider(USER, GOAL, TASK + 1, "r-2");
    }

    @Test
    @DisplayName("终态任务：写 task_done，dedupe=sha256(task_done|task|task:id:run:run:status|user)")
    void terminalTaskWritesTaskDoneEvent() {
        LocalDateTime endedAt = LocalDateTime.of(2026, 11, 29, 10, 30);
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(row(TASK, USER, "done", RUN, GOAL, endedAt)));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(1, summary.created());
        assertEquals(0, summary.deduplicated());
        assertEquals(0, summary.skipped());
        assertEquals(0, summary.failed());
        verify(triggerMapper).selectRecentTerminalRuns(any(), anyInt());

        InternalAutonomyInboxEventRequest request = capturedRequest();
        assertEquals(Long.valueOf(USER), request.getUserId());
        assertEquals(Long.valueOf(GOAL), request.getGoalId());
        assertEquals("task_done", request.getEventType());
        assertEquals("task", request.getSource());
        assertEquals("task:101:run:r-1:done", request.getSourceId());
        assertEquals("medium", request.getPayloadJson().get("risk"));
        assertEquals(sha256Hex("task_done|task|task:101:run:r-1:done|7"),
                dedupeKey(request.getEventType(), request.getSource(),
                        request.getSourceId(), request.getUserId()));
        assertEquals(101L, ((Number) request.getPayloadJson().get("task_id")).longValue());
        assertEquals(RUN, request.getPayloadJson().get("run_id"));
        assertEquals("done", request.getPayloadJson().get("task_status"));
        assertEquals(55L, ((Number) request.getPayloadJson().get("goal_id")).longValue());
        assertEquals(endedAt.toString(), request.getPayloadJson().get("ended_at"));
    }

    @Test
    @DisplayName("无 goal 的任务跳过：不写 inbox 事件")
    void taskWithoutGoalIsSkipped() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(row(TASK, USER, "done", RUN, null, LocalDateTime.now())));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(0, summary.created());
        assertEquals(1, summary.skipped());
        verify(inboxService, never()).createEvent(any());
    }

    @Test
    @DisplayName("重复扫描：同 dedupe_key 返回已有行，不重复创建")
    void repeatedScanIsDeduplicated() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(row(TASK, USER, "done", RUN, GOAL, LocalDateTime.now())));

        assertEquals(1, trigger.runOnce().created());
        AutonomyTriggerSummary rerun = trigger.runOnce();

        assertEquals(0, rerun.created());
        assertEquals(1, rerun.deduplicated());
        assertEquals(1, seenDedupeKeys.size());
    }

    @Test
    @DisplayName("同任务不同终态（run/status 变化）：dedupe 不同，产生新事件")
    void differentRunOrStatusProducesNewEvent() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(
                        row(TASK, USER, "error", RUN, GOAL, LocalDateTime.now()),
                        row(TASK, USER, "cancelled", "r-2", GOAL, LocalDateTime.now())));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.created());
        assertEquals(2, seenDedupeKeys.size());
    }

    @Test
    @DisplayName("跨用户隔离：同 task/run 不同 user 产生两条事件")
    void crossUserIsIsolated() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(
                        row(TASK, USER, "done", RUN, GOAL, LocalDateTime.now()),
                        row(TASK, OTHER_USER, "done", RUN, GOAL, LocalDateTime.now())));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.created());
        assertEquals(2, seenDedupeKeys.size());
    }

    @Test
    @DisplayName("单条异常隔离：第一条 failed，第二条照常写入")
    void writeFailureIsIsolatedPerRow() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(
                        row(TASK, USER, "done", RUN, GOAL, LocalDateTime.now()),
                        row(TASK + 1, USER, "error", "r-9", GOAL, LocalDateTime.now())));
        when(inboxService.createEvent(any()))
                .thenThrow(new IllegalStateException("inbox boom"))
                .thenAnswer(invocation -> dedupe(invocation.getArgument(0)));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.scanned());
        assertEquals(1, summary.failed());
        assertEquals(1, summary.created());
    }

    @Test
    @DisplayName("字段残缺行（缺 run_id / user_id）按 skipped 处理")
    void incompleteRowsAreSkipped() {
        Map<String, Object> missingRun = row(TASK, USER, "done", "", GOAL,
                LocalDateTime.now());
        Map<String, Object> missingUser = row(TASK + 1, 0L, "done", RUN, GOAL,
                LocalDateTime.now());
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(missingRun, missingUser));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.skipped());
        assertEquals(0, summary.created());
        verify(inboxService, never()).createEvent(any());
    }

    private InternalAutonomyInboxEventData dedupe(InternalAutonomyInboxEventRequest request) {
        if (request == null) {
            // when(...) 打桩时会以 null 参数调用既有 answer，直接返回占位
            return null;
        }
        String key = dedupeKey(request.getEventType(), request.getSource(),
                request.getSourceId(), request.getUserId());
        return new InternalAutonomyInboxEventData(!seenDedupeKeys.add(key), null);
    }

    private InternalAutonomyInboxEventRequest capturedRequest() {
        org.mockito.ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                org.mockito.ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        return captor.getValue();
    }

    private static Map<String, Object> row(long taskId, long userId, String status,
                                           String runId, Long goalId, LocalDateTime endedAt) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("task_id", taskId);
        row.put("user_id", userId);
        row.put("task_status", status);
        row.put("run_id", runId);
        row.put("goal_id", goalId);
        row.put("ended_at", endedAt);
        return row;
    }

    private static String dedupeKey(String eventType, String source, String sourceId,
                                    long userId) {
        return sha256Hex(eventType + "|" + source + "|" + sourceId + "|" + userId);
    }

    private static String sha256Hex(String input) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return java.util.HexFormat.of().formatHex(
                    digest.digest(input.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    @Test
    @DisplayName("摘要 disabled 标志默认为 false，且事件写入使用请求自带 user/goal")
    void summaryFlagsAreStable() {
        when(triggerMapper.selectRecentTerminalRuns(any(), anyInt()))
                .thenReturn(List.of(row(TASK, USER, "done", RUN, GOAL, null)));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertFalse(summary.disabled());
        assertEquals(1, summary.created());
        InternalAutonomyInboxEventRequest request = capturedRequest();
        assertEquals(Long.valueOf(USER), request.getUserId());
        assertEquals(Long.valueOf(GOAL), request.getGoalId());
    }
}