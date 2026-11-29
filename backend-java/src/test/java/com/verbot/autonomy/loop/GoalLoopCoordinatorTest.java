package com.verbot.autonomy.loop;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.util.HexFormat;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class GoalLoopCoordinatorTest {

    private static final LocalDateTime NOW = LocalDateTime.of(2026, 11, 29, 10, 0);

    @Mock
    private AgentGoalMapper goalMapper;
    @Mock
    private AutonomyTriggerMapper triggerMapper;

    private final ObjectMapper objectMapper = new ObjectMapper();
    private AutonomyProperties properties;
    private GoalLoopCoordinator coordinator;
    private AgentGoal goal;

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        properties.getLoop().setEnabled(true);
        properties.getLoop().setMaxAutoContinuations(3);
        properties.getLoop().setNoProgressLimit(2);
        properties.getLoop().setMinIntervalMinutes(5);
        properties.getLoop().setMaxIntervalMinutes(5);
        coordinator = new GoalLoopCoordinator(properties, goalMapper, triggerMapper, objectMapper);
        goal = goal();
        when(goalMapper.selectOwnedForUpdate(10L, 7L)).thenReturn(goal);
        when(triggerMapper.selectLatestRun(55L)).thenReturn(run("r-1", "completed", "报告：已生成交付物"));
        lenient().when(triggerMapper.updateLoopState(eq(10L), eq(7L), eq(2), any(), any())).thenReturn(1);
    }

    @Test
    @DisplayName("L3 + done + 报告 + 未达上限 → 有限续跑并推进 next_action_at")
    void l3DoneContinuesBounded() {
        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.CONTINUE, decision.action());
        assertEquals("bounded_continue", decision.reason());
        assertNotNull(decision.nextActionAt());
        assertEquals(NOW.plusMinutes(5), decision.nextActionAt());
        ArgumentCaptor<String> state = ArgumentCaptor.forClass(String.class);
        verify(triggerMapper).updateLoopState(eq(10L), eq(7L), eq(2), state.capture(), eq(decision.nextActionAt()));
        assertEquals("r-1", objectMapper.readTree(state.getValue()).get("last_handled_run_id").asString());
        assertEquals(1, objectMapper.readTree(state.getValue()).get("auto_continuations").asInt());
    }

    @Test
    @DisplayName("L2 不自动续跑，转提案并清空 next_action_at")
    void l2Proposes() {
        goal.setAutonomyLevel("L2");

        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.PROPOSE, decision.action());
        assertEquals("loop_requires_l3", decision.reason());
        assertNull(decision.nextActionAt());
    }

    @Test
    @DisplayName("同一 run 重复反射直接丢弃，不重复推进")
    void duplicateRunDrops() {
        goal.setLoopStateJson("{\"last_handled_run_id\":\"r-1\"}");

        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.DROP, decision.action());
        assertEquals("already_reflected", decision.reason());
        verify(triggerMapper, never()).updateLoopState(eq(10L), eq(7L), anyInt(), any(), any());
    }

    @Test
    @DisplayName("陈旧 run 或 goal_id 不匹配直接丢弃")
    void staleRunDrops() {
        when(triggerMapper.selectLatestRun(55L)).thenReturn(run("r-old", "completed", "旧报告"));

        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.DROP, decision.action());
        assertEquals("stale_run", decision.reason());
    }

    @Test
    @DisplayName("error/cancelled 不自动重试，转提案")
    void failedTaskProposes() {
        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("error"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.PROPOSE, decision.action());
        assertEquals("task_not_completed", decision.reason());
    }

    @Test
    @DisplayName("相同报告证据连续两次判定无进展，停止自动链")
    void noProgressStopsLoop() {
        String evidence = sha256("done|completed|报告：已生成交付物");
        goal.setLoopStateJson("{\"last_evidence_hash\":\"" + evidence + "\",\"no_progress_count\":1}");

        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.PROPOSE, decision.action());
        assertEquals("no_progress", decision.reason());
    }

    @Test
    @DisplayName("达到自动续跑次数上限后转提案")
    void continuationLimitStopsLoop() {
        goal.setLoopStateJson("{\"auto_continuations\":3}");

        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.PROPOSE, decision.action());
        assertEquals("continuation_limit", decision.reason());
    }

    @Test
    @DisplayName("CAS 更新失败时不宣称已安排下一步")
    void versionConflictProposes() {
        when(triggerMapper.updateLoopState(eq(10L), eq(7L), eq(2), any(), any())).thenReturn(0);

        GoalLoopCoordinator.Decision decision = coordinator.reflect(event("done"), goal, NOW);

        assertEquals(GoalLoopCoordinator.Action.PROPOSE, decision.action());
        assertEquals("loop_version_conflict", decision.reason());
    }

    private static AgentGoal goal() {
        AgentGoal goal = new AgentGoal();
        goal.setId(10L);
        goal.setUserId(7L);
        goal.setAgentId(3L);
        goal.setStatus("active");
        goal.setAutonomyLevel("L3");
        goal.setCurrentTaskId(55L);
        goal.setSuccessCriteria("生成可验证的交付物");
        goal.setVersion(2);
        return goal;
    }

    private static Map<String, Object> run(String runId, String endedReason, String report) {
        return Map.of(
                "run_id", runId,
                "state", "ended",
                "ended_reason", endedReason,
                "report_status", "done",
                "report_summary", report,
                "goal_id", 10L);
    }

    private static InternalAutonomyInboxItem event(String status) {
        return new InternalAutonomyInboxItem(1L, 7L, 10L, "task_done", "task",
                "task:55:run:r-1:" + status,
                Map.of("task_id", 55L, "run_id", "r-1", "task_status", status, "goal_id", 10L),
                "dedupe", "processing", NOW, "worker", NOW.plusSeconds(60), 1, null,
                NOW, NOW, null);
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }
}
