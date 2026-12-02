package com.verbot.autonomy.goal.achieved;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.goal.service.AutonomyGoalException;
import com.verbot.autonomy.goal.service.AutonomyGoalService;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.time.LocalDateTime;
import java.util.LinkedHashMap;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * P2-01 达成编排单测：默认关闭零依赖调用；只按结构化证据写入；重复扫描幂等；
 * 终态不覆盖；状态机拒绝时不抛出。
 */
@ExtendWith(MockitoExtension.class)
class GoalAchievedServiceTest {

    private static final LocalDateTime NOW = LocalDateTime.of(2026, 12, 2, 10, 0);

    private static final long USER = 7L;

    private static final long GOAL = 10L;

    private static final long TASK = 55L;

    private static final String RUN = "r-1";

    @Mock
    private AgentGoalMapper goalMapper;

    @Mock
    private AutonomyTriggerMapper triggerMapper;

    @Mock
    private AutonomyGoalService goalService;

    private AutonomyProperties properties;

    private GoalAchievedService service;

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        properties.getGoal().getAchievedEvaluator().setEnabled(true);
        properties.getGoal().getAchievedEvaluator().setMaxRunAgeMinutes(120);
        service = new GoalAchievedService(properties, goalMapper, triggerMapper,
                new GoalAchievedEvaluator(), goalService);
        lenient().when(goalMapper.selectOwned(GOAL, USER)).thenReturn(goal("active"));
        lenient().when(triggerMapper.selectLatestRun(TASK))
                .thenReturn(runRow(RUN, "ended", "completed", "已生成交付物", NOW.minusMinutes(5)));
    }

    @Test
    @DisplayName("默认关闭：不读目标/run、不调用目标服务")
    void disabledIsZeroDependencyCall() {
        properties.getGoal().getAchievedEvaluator().setEnabled(false);

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertFalse(outcome.achieved());
        assertEquals("disabled", outcome.reason());
        verifyNoInteractions(goalMapper, triggerMapper, goalService);
    }

    @Test
    @DisplayName("结构化证据充分 → 经 AutonomyGoalService 置 achieved 一次")
    void sufficientEvidenceAchieves() {
        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertTrue(outcome.achieved());
        assertEquals("achieved", outcome.reason());
        assertEquals(RUN, outcome.runId());
        ArgumentCaptor<AutonomyGoalPatchRequest> patch =
                ArgumentCaptor.forClass(AutonomyGoalPatchRequest.class);
        verify(goalService).patch(eq(USER), eq(String.valueOf(GOAL)), patch.capture());
        assertEquals("achieved", patch.getValue().getStatus());
        assertEquals(1, patch.getValue().providedFields().size());
    }

    @Test
    @DisplayName("缺报告：不迁移、不写事件")
    void missingReportIsRejected() {
        when(triggerMapper.selectLatestRun(TASK))
                .thenReturn(runRow(RUN, "ended", "completed", "   ", NOW.minusMinutes(5)));

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertEquals("report_missing", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("缺成功标准：不迁移")
    void missingSuccessCriteriaIsRejected() {
        when(goalMapper.selectOwned(GOAL, USER)).thenReturn(goalWith("active", null));

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertEquals("success_criteria_missing", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("陈旧 run（超过新鲜度上限）：不迁移")
    void staleRunIsRejected() {
        when(triggerMapper.selectLatestRun(TASK))
                .thenReturn(runRow(RUN, "ended", "completed", "已生成交付物", NOW.minusMinutes(121)));

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertEquals("run_stale", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("run 不是最新 attempt：不迁移")
    void nonLatestRunIsRejected() {
        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, "r-old", NOW);

        assertEquals("run_not_latest", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("run 非 completed（error）：不迁移，即便 summary 声称完成")
    void runNotCompletedIsRejected() {
        when(triggerMapper.selectLatestRun(TASK))
                .thenReturn(runRow(RUN, "ended", "error", "模型自述：目标已完成", NOW.minusMinutes(5)));

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertEquals("run_not_completed", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("run 仍 running：不迁移")
    void runningRunIsRejected() {
        when(triggerMapper.selectLatestRun(TASK))
                .thenReturn(runRow(RUN, "running", null, "执行中", NOW.minusMinutes(5)));

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertEquals("run_not_ended", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("重复扫描幂等：第二次读到 achieved 后不再调用 patch")
    void repeatedScanDoesNotRepeatTransition() {
        GoalAchievedService.Outcome first = service.consider(USER, GOAL, TASK, RUN, NOW);
        assertTrue(first.achieved());

        when(goalMapper.selectOwned(GOAL, USER)).thenReturn(goalWith("achieved", "生成可验证交付物"));
        GoalAchievedService.Outcome second = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertFalse(second.achieved());
        assertEquals("goal_not_active", second.reason());
        verify(goalService, times(1)).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("终态不覆盖：achieved/abandoned 目标不再迁移")
    void terminalGoalIsNotOverwritten() {
        for (String status : new String[]{"achieved", "abandoned"}) {
            when(goalMapper.selectOwned(GOAL, USER)).thenReturn(goalWith(status, "生成可验证交付物"));

            GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

            assertEquals("goal_not_active", outcome.reason(), status);
        }
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("目标不存在/越权：goal_not_found，不写")
    void missingGoalIsRejected() {
        when(goalMapper.selectOwned(GOAL, USER)).thenReturn(null);

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertEquals("goal_not_found", outcome.reason());
        verify(goalService, never()).patch(anyLong(), anyString(), any());
    }

    @Test
    @DisplayName("状态机拒绝（409）：返回拒绝结果且不抛出")
    void stateMachineRejectionIsContained() {
        when(goalService.patch(anyLong(), anyString(), any()))
                .thenThrow(AutonomyGoalException.conflict("AUTONOMY_GOAL_STATE_CONFLICT",
                        "非法状态迁移"));

        GoalAchievedService.Outcome outcome = service.consider(USER, GOAL, TASK, RUN, NOW);

        assertFalse(outcome.achieved());
        assertEquals("goal_patch_rejected:AUTONOMY_GOAL_STATE_CONFLICT", outcome.reason());
    }

    private static AgentGoal goal(String status) {
        return goalWith(status, "生成可验证交付物");
    }

    private static AgentGoal goalWith(String status, String criteria) {
        AgentGoal goal = new AgentGoal();
        goal.setId(GOAL);
        goal.setUserId(USER);
        goal.setStatus(status);
        goal.setSuccessCriteria(criteria);
        goal.setCurrentTaskId(TASK);
        goal.setVersion(2);
        return goal;
    }

    private static Map<String, Object> runRow(String runId, String state, String endedReason,
                                              String report, LocalDateTime endedAt) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("run_id", runId);
        row.put("task_id", TASK);
        row.put("attempt_no", 1);
        row.put("state", state);
        row.put("ended_reason", endedReason);
        row.put("report_status", "done");
        row.put("report_summary", report);
        row.put("goal_id", GOAL);
        row.put("ended_at", endedAt == null ? null : endedAt);
        return row;
    }
}