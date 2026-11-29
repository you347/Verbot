package com.verbot.autonomy.trigger.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.trigger.dto.AutonomyTriggerSummary;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * 目标定时触发器单测（K2-TRIGGER）：到期 active 目标写 timer 事件、
 * dedupe 含 goal_id/next_action_at、不推进 next_action_at、交叉用户隔离、异常隔离。
 */
class AutonomyGoalTimerTriggerTest {

    private static final long USER = 7L;

    private static final long OTHER_USER = 8L;

    private static final long GOAL = 10L;

    private static final LocalDateTime DUE_AT = LocalDateTime.of(2026, 11, 29, 10, 0);

    private AutonomyProperties properties;

    private AutonomyTriggerMapper triggerMapper;

    private AutonomyInboxService inboxService;

    private GoalTimerTrigger trigger;

    private final Set<String> seenDedupeKeys = new HashSet<>();

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        properties.setEnabled(true);
        triggerMapper = mock(AutonomyTriggerMapper.class);
        inboxService = mock(AutonomyInboxService.class);
        trigger = new GoalTimerTrigger(properties, triggerMapper, inboxService);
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
        verifyNoInteractions(triggerMapper, inboxService);
    }

    @Test
    @DisplayName("到期目标：写 timer 事件，dedupe 含 goal_id/next_action_at")
    void dueGoalWritesTimerEvent() {
        when(triggerMapper.selectDueGoals(any(), anyInt()))
                .thenReturn(List.of(goal(GOAL, USER, DUE_AT)));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(1, summary.created());
        assertEquals(0, summary.deduplicated());
        assertEquals(0, summary.skipped());
        assertEquals(0, summary.failed());

        InternalAutonomyInboxEventRequest request = capturedRequest();
        assertEquals(Long.valueOf(USER), request.getUserId());
        assertEquals(Long.valueOf(GOAL), request.getGoalId());
        assertEquals("timer", request.getEventType());
        assertEquals("goal", request.getSource());
        assertEquals("goal:10:next:" + DUE_AT, request.getSourceId());
        assertEquals("low", request.getPayloadJson().get("risk"));
        assertEquals(DUE_AT.toString(), request.getPayloadJson().get("next_action_at"));
        assertEquals(sha256Hex("timer|goal|goal:10:next:" + DUE_AT + "|7"),
                dedupeKey(request.getEventType(), request.getSource(),
                        request.getSourceId(), request.getUserId()));
        // 不推进 next_action_at：触发器只读，不写 current_task/goal
        verify(triggerMapper, never()).updateCurrentTask(anyLong(), anyLong(), anyLong());
    }

    @Test
    @DisplayName("重复扫描：同 goal + 同 next_action_at 去重，不重复写事件")
    void repeatedScanIsDeduplicated() {
        when(triggerMapper.selectDueGoals(any(), anyInt()))
                .thenReturn(List.of(goal(GOAL, USER, DUE_AT)));

        assertEquals(1, trigger.runOnce().created());
        AutonomyTriggerSummary rerun = trigger.runOnce();

        assertEquals(0, rerun.created());
        assertEquals(1, rerun.deduplicated());
        assertEquals(1, seenDedupeKeys.size());
    }

    @Test
    @DisplayName("next_action_at 变化：产生新 timer 事件")
    void advancedNextActionProducesNewEvent() {
        LocalDateTime later = DUE_AT.plusDays(1);
        when(triggerMapper.selectDueGoals(any(), anyInt()))
                .thenReturn(List.of(goal(GOAL, USER, DUE_AT)))
                .thenReturn(List.of(goal(GOAL, USER, later)));

        assertEquals(1, trigger.runOnce().created());
        AutonomyTriggerSummary next = trigger.runOnce();

        assertEquals(1, next.created());
        assertEquals(2, seenDedupeKeys.size());
    }

    @Test
    @DisplayName("跨用户隔离：同 goal_id/next_action_at 不同 user 各写一条")
    void crossUserIsIsolated() {
        when(triggerMapper.selectDueGoals(any(), anyInt()))
                .thenReturn(List.of(
                        goal(GOAL, USER, DUE_AT),
                        goal(GOAL, OTHER_USER, DUE_AT)));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.created());
        assertEquals(2, seenDedupeKeys.size());
    }

    @Test
    @DisplayName("缺 id/user/next_action_at 的目标跳过")
    void incompleteGoalsAreSkipped() {
        AgentGoal noId = goal(GOAL, USER, DUE_AT);
        noId.setId(null);
        AgentGoal noNext = goal(GOAL, USER, DUE_AT);
        noNext.setNextActionAt(null);
        when(triggerMapper.selectDueGoals(any(), anyInt()))
                .thenReturn(List.of(noId, noNext));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.skipped());
        assertEquals(0, summary.created());
        verify(inboxService, never()).createEvent(any());
    }

    @Test
    @DisplayName("单条异常隔离：第一条 failed，第二条照常写入")
    void writeFailureIsIsolatedPerGoal() {
        when(triggerMapper.selectDueGoals(any(), anyInt()))
                .thenReturn(List.of(goal(GOAL, USER, DUE_AT),
                        goal(GOAL + 1, USER, DUE_AT)));
        when(inboxService.createEvent(any()))
                .thenThrow(new IllegalStateException("inbox boom"))
                .thenAnswer(invocation -> dedupe(invocation.getArgument(0)));

        AutonomyTriggerSummary summary = trigger.runOnce();

        assertEquals(2, summary.scanned());
        assertEquals(1, summary.failed());
        assertEquals(1, summary.created());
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
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        return captor.getValue();
    }

    private static AgentGoal goal(long id, long userId, LocalDateTime nextActionAt) {
        AgentGoal goal = new AgentGoal();
        goal.setId(id);
        goal.setUserId(userId);
        goal.setStatus("active");
        goal.setTitle("测试目标");
        goal.setAutonomyLevel("L2");
        goal.setNextActionAt(nextActionAt);
        return goal;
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
}