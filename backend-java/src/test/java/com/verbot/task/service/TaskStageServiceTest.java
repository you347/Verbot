package com.verbot.task.service;

import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.Mockito.when;

/**
 * P5/V6 {@link TaskStageService} 测试。
 *
 * <p>覆盖 {@code AGENT-EXECUTION-SPEC.md} §5.2 七条顺序的每一分支，以及列表批量派生
 * 与详情单条派生结果一致。全部 Mockito，不连 MySQL。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskStageServiceTest {

    @Mock
    private TaskRunService taskRunService;

    @Mock
    private TaskMandateService taskMandateService;

    @Mock
    private JdbcTemplate jdbcTemplate;

    @InjectMocks
    private TaskStageService service;

    private static Task task(long id, String status) {
        Task task = new Task();
        task.setId(id);
        task.setStatus(status);
        return task;
    }

    private static TaskRun runningRun(Long taskId, LocalDateTime heartbeatAt) {
        TaskRun run = new TaskRun();
        run.setTaskId(taskId);
        run.setRunId("run-" + taskId);
        run.setAttemptNo(1);
        run.setState(TaskRunService.STATE_RUNNING);
        run.setStartedAt(heartbeatAt == null ? LocalDateTime.now() : heartbeatAt);
        run.setHeartbeatAt(heartbeatAt);
        run.setCreatedAt(run.getStartedAt());
        return run;
    }

    private static TaskRun pendingRun(Long taskId) {
        TaskRun run = new TaskRun();
        run.setTaskId(taskId);
        run.setRunId("run-" + taskId);
        run.setAttemptNo(1);
        run.setState(TaskRunService.STATE_PENDING);
        run.setCreatedAt(LocalDateTime.now());
        return run;
    }

    // ------------------------------------------------------------------
    // 七条顺序逐分支
    // ------------------------------------------------------------------

    @Test
    @DisplayName("1) done/cancelled/error → ended")
    void rule1_terminalStatuses() {
        for (String status : List.of("done", "cancelled", "error")) {
            assertEquals(TaskStageService.STAGE_ENDED,
                    service.derive(task(1L, status), runningRun(1L, LocalDateTime.now()), true));
        }
    }

    @Test
    @DisplayName("2) waiting_input + 未撤销 Mandate → person/answer")
    void rule2_waitingInputWithMandate() {
        assertEquals(TaskStageService.STAGE_PERSON_ANSWER,
                service.derive(task(2L, "waiting_input"), null, true));
    }

    @Test
    @DisplayName("2) waiting_input 但无有效 Mandate → 不显示待你确认（落到 idle）")
    void rule2_waitingInputWithoutMandate() {
        assertEquals(TaskStageService.STAGE_IDLE,
                service.derive(task(2L, "waiting_input"), null, false));
    }

    @Test
    @DisplayName("3) retrying → working/queued（即使有 running run 也先命中）")
    void rule3_retrying() {
        assertEquals(TaskStageService.STAGE_WORKING_QUEUED,
                service.derive(task(3L, "retrying"), null, false));
        assertEquals(TaskStageService.STAGE_WORKING_QUEUED,
                service.derive(task(3L, "retrying"), runningRun(3L, LocalDateTime.now()), true));
    }

    @Test
    @DisplayName("3) created/planning 且无 running run → working/queued")
    void rule3_createdOrPlanningWithoutRunningRun() {
        assertEquals(TaskStageService.STAGE_WORKING_QUEUED,
                service.derive(task(3L, "created"), null, false));
        assertEquals(TaskStageService.STAGE_WORKING_QUEUED,
                service.derive(task(3L, "planning"), pendingRun(3L), false));
    }

    @Test
    @DisplayName("4) 有 running run 且心跳新鲜 → working")
    void rule4_runningWithFreshHeartbeat() {
        TaskRun run = runningRun(4L, LocalDateTime.now().minusSeconds(10));
        assertEquals(TaskStageService.STAGE_WORKING,
                service.derive(task(4L, "executing"), run, true));
        // created + 已在跑（派发竞态窗口）也不该显示排队
        assertEquals(TaskStageService.STAGE_WORKING,
                service.derive(task(4L, "created"), run, true));
    }

    @Test
    @DisplayName("5) 有 running run 但心跳超时 → person/recovery")
    void rule5_runningWithStaleHeartbeat() {
        TaskRun run = runningRun(5L, LocalDateTime.now().minusSeconds(120));
        assertEquals(TaskStageService.STAGE_PERSON_RECOVERY,
                service.derive(task(5L, "executing"), run, true));
    }

    @Test
    @DisplayName("5) 心跳为 NULL 时用 started_at/created_at 兜底判新鲜")
    void rule5_heartbeatFallback() {
        TaskRun run = runningRun(6L, null);
        run.setStartedAt(LocalDateTime.now().minusSeconds(5));
        run.setCreatedAt(run.getStartedAt());
        assertTrue(service.isHeartbeatFresh(run));
        assertEquals(TaskStageService.STAGE_WORKING,
                service.derive(task(6L, "executing"), run, true));

        run.setStartedAt(LocalDateTime.now().minusSeconds(200));
        run.setCreatedAt(run.getStartedAt());
        assertFalse(service.isHeartbeatFresh(run));
        assertEquals(TaskStageService.STAGE_PERSON_RECOVERY,
                service.derive(task(6L, "executing"), run, true));
    }

    @Test
    @DisplayName("6) executing 但无 running run（null/pending）→ person/recovery")
    void rule6_executingWithoutRunningRun() {
        assertEquals(TaskStageService.STAGE_PERSON_RECOVERY,
                service.derive(task(7L, "executing"), null, true));
        assertEquals(TaskStageService.STAGE_PERSON_RECOVERY,
                service.derive(task(7L, "executing"), pendingRun(7L), true));
    }

    @Test
    @DisplayName("7) 其他 → idle")
    void rule7_idle() {
        assertEquals(TaskStageService.STAGE_IDLE,
                service.derive(task(8L, "waiting_input"), null, false));
        assertEquals(TaskStageService.STAGE_IDLE,
                service.derive(task(8L, null), null, false));
    }

    // ------------------------------------------------------------------
    // 列表批量 vs 详情一致
    // ------------------------------------------------------------------

    @Test
    @DisplayName("批量派生与详情派生结果一致（两次查询，无 N+1）")
    void batchMatchesSingleDerive() {
        LocalDateTime fresh = LocalDateTime.now().minusSeconds(10);
        Map<String, Object> runRow = Map.of(
                "task_id", 10L,
                "run_id", "run-10",
                "state", "running",
                "attempt_no", 1,
                "started_at", fresh,
                "heartbeat_at", fresh,
                "created_at", fresh);
        when(jdbcTemplate.queryForList(
                argThat(sql -> sql != null && sql.contains("FROM task_runs")),
                any(Object[].class)))
                .thenReturn(List.of(runRow));
        when(jdbcTemplate.queryForList(
                argThat(sql -> sql != null && sql.contains("FROM task_mandates")),
                any(Object[].class)))
                .thenReturn(List.of(Map.of("task_id", 10L), Map.of("task_id", 20L)));

        Task working = task(10L, "executing");
        Task waiting = task(20L, "waiting_input");
        Task done = task(30L, "done");

        Map<Long, String> stages = service.deriveBatch(List.of(working, waiting, done));

        assertEquals(TaskStageService.STAGE_WORKING, stages.get(10L));
        assertEquals(TaskStageService.STAGE_PERSON_ANSWER, stages.get(20L));
        assertEquals(TaskStageService.STAGE_ENDED, stages.get(30L));

        // 详情路径：同一规则 + 单条查询
        when(taskRunService.findActiveRun(10L)).thenReturn(runningRun(10L, fresh));
        when(taskRunService.findActiveRun(20L)).thenReturn(null);
        when(taskMandateService.findByTaskId(10L)).thenReturn(new TaskMandateService.Mandate(
                1L, Map.of(), "pv", null));
        when(taskMandateService.findByTaskId(20L)).thenReturn(new TaskMandateService.Mandate(
                2L, Map.of(), "pv", null));

        assertEquals(stages.get(10L), service.derive(working));
        assertEquals(stages.get(20L), service.derive(waiting));
        assertEquals(stages.get(30L), service.derive(done));
    }

    @Test
    @DisplayName("空列表批量派生返回空 Map")
    void batchEmpty() {
        assertTrue(service.deriveBatch(List.of()).isEmpty());
    }
}
