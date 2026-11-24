package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunStopData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.TaskStopData;
import com.verbot.task.service.TaskService;
import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.jdbc.core.JdbcTemplate;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-9 / V2-A5 真库验收：{@code agent_run_id ↔ task_runs ↔ tasks} 反查与 owner-only 控制面。
 *
 * <p><b>隔离</b>：只连 {@code verbot_test}（{@link RealDbTestSupport} guard），不再依赖
 * G-B2 历史 E2E 任务 {@code 10714171343}。每个用例自建 user/agent（固定测试基线）
 * + task/run 终态 fixture，用唯一 task_id 精确清理（events/runs/mandates/tasks 子→父）。</p>
 *
 * <p><b>只读纪律</b>：detail 路径只 SELECT；stop 路径 mock {@link TaskService}，
 * 用例内以 COUNT 证明任务/运行表行数不变。fixture 行由 {@link #cleanup()} 删除。</p>
 */
class AgentRunControlRealDbTest {

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    private static JdbcTemplate jdbc;

    private static AgentRunQueryService queryService;

    private static TaskService taskService;

    private static AgentRunControlService controlService;

    /** 每例 fixture：parent task（终态 done）+ 终态 run。 */
    private long taskId;

    private String runId;

    /** 每例额外行（软删任务/子任务），统一清理。 */
    private final List<Long> extraTaskIds = new ArrayList<>();

    @BeforeAll
    static void initRealMysql() {
        RealDbTestSupport.assumeAvailable();
        jdbc = RealDbTestSupport.jdbcTemplate();
        queryService = new AgentRunQueryService(jdbc);
        taskService = Mockito.mock(TaskService.class);
        controlService = new AgentRunControlService(queryService, taskService);
    }

    @BeforeEach
    void fixture() {
        Mockito.reset(taskService);
        long userId = RealDbTestSupport.BASELINE_USER_ID;
        long agentId = RealDbTestSupport.BASELINE_AGENT_ID;
        taskId = uniqueTaskId();
        runId = UUID.randomUUID().toString();
        insertTask(taskId, userId, agentId, null, 0, "done", "v2a5-run-control");
        insertRun(runId, taskId, "ended", "completed",
                LocalDateTime.now().minusMinutes(2), LocalDateTime.now().minusMinutes(1));
    }

    @AfterEach
    void cleanup() {
        for (Long id : extraTaskIds) {
            deleteTask(id);
        }
        extraTaskIds.clear();
        deleteTask(taskId);
    }

    // ------------------------------------------------------------------
    // V-1：run_id 反查 detail + stop 反查
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库 detail：run_id 反查 task，字段与 DB 逐项一致")
    void realDb_detailByRunId_matchesDb() {
        Map<String, Object> run = runRow(runId);
        long owner = ((Number) run.get("user_id")).longValue();

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");

        AgentRunItem item = queryService.getAgentRun(owner, runId);

        assertEquals(runId, item.getAgentRunId());
        assertEquals(taskId, item.getTaskId());
        assertEquals(run.get("status"), item.getStatus());
        assertEquals(run.get("run_state"), item.getRunState());
        assertEquals(((Number) run.get("attempt_no")).intValue(), item.getAttemptNo());
        assertEquals(toLocalDateTime(run.get("started_at")), item.getStartedAt());
        assertEquals(toLocalDateTime(run.get("ended_at")), item.getEndedAt());
        assertEquals(run.get("ended_reason"), item.getEndedReason());
        assertEquals(run.get("workspace_path"), item.getWorkspacePath());
        assertEquals(run.get("result_summary"), item.getSummary());
        assertEquals(((Number) run.get("agent_id")).longValue(), item.getAgentId());
        assertEquals(run.get("agent_name"), item.getAgentName());
        assertNull(item.getParentTaskId());
        assertNull(item.getParentAgentId(), "顶层任务 parent_agent_id 必须为 null");

        assertEquals(tasksBefore, count("tasks"), "detail 不得写 tasks");
        assertEquals(runsBefore, count("task_runs"), "detail 不得写 task_runs");
        System.out.printf("V2-A5 detail: run=%s -> task=%d owner=%d%n", runId, taskId, owner);
    }

    @Test
    @DisplayName("真库 detail：子任务 run 派生 parent_task_id / parent_agent_id")
    void realDb_childRun_detailDerivesParent() {
        long childId = uniqueTaskId();
        String childRunId = UUID.randomUUID().toString();
        extraTaskIds.add(childId);
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        long agentId = RealDbTestSupport.BASELINE_AGENT_ID;
        insertTask(childId, owner, agentId, taskId, 0, "done", "v2a5-run-control-child");
        insertRun(childRunId, childId, "ended", "completed",
                LocalDateTime.now().minusSeconds(30), LocalDateTime.now());

        AgentRunItem item = queryService.getAgentRun(owner, childRunId);

        assertEquals(childId, item.getTaskId());
        assertEquals(taskId, item.getParentTaskId());
        assertEquals(agentId, item.getParentAgentId(), "父 Agent 由父任务 agent 派生");
        assertEquals(agentId, item.getAgentId());
    }

    @Test
    @DisplayName("真库 stop 反查：run_id → task 后调用既有 stop(task_id)，不写任务表")
    void realDb_stopReversesRunToTask() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        when(taskService.stop(taskId))
                .thenReturn(new TaskStopData(taskId, "cancelled", LocalDateTime.now(), "已下发停止指令"));

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");

        AgentRunStopData data = controlService.stopAgentRun(owner, runId);

        assertEquals(runId, data.getAgentRunId());
        assertEquals(taskId, data.getTaskId());
        assertEquals("cancelled", data.getStatus());
        verify(taskService).stop(taskId);
        assertEquals(tasksBefore, count("tasks"));
        assertEquals(runsBefore, count("task_runs"));
    }

    // ------------------------------------------------------------------
    // V-1：404 / 400
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库 404：跨用户 / 不存在 UUID / 软删任务 run，均不调用 stop")
    void realDb_ownershipAndSoftDelete_404() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        long other = RealDbTestSupport.OTHER_USER_ID;
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(other, runId)).getCode());
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> controlService.stopAgentRun(other, runId)).getCode());

        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(owner,
                                "00000000-0000-0000-0000-000000000000")).getCode());

        // 软删任务上的 run：SQL owner + is_deleted 过滤后统一 404
        long deletedTaskId = uniqueTaskId();
        String deletedRunId = UUID.randomUUID().toString();
        extraTaskIds.add(deletedTaskId);
        insertTask(deletedTaskId, owner, RealDbTestSupport.BASELINE_AGENT_ID, null,
                1, "done", "v2a5-run-control-deleted");
        insertRun(deletedRunId, deletedTaskId, "ended", "completed",
                LocalDateTime.now().minusMinutes(1), LocalDateTime.now());

        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(owner, deletedRunId)).getCode());
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> controlService.stopAgentRun(owner, deletedRunId)).getCode());

        verify(taskService, never()).stop(anyLong());
    }

    @Test
    @DisplayName("真库 400：非法 run_id 不查库、不调用 stop")
    void realDb_invalidRunId_400() {
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> queryService.getAgentRun(1L, "not-a-uuid")).getCode());
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class,
                        () -> controlService.stopAgentRun(1L, "not-a-uuid")).getCode());
        verify(taskService, never()).stop(anyLong());
    }

    // ------------------------------------------------------------------
    // 夹具 / 清理
    // ------------------------------------------------------------------

    private void insertTask(long id, long userId, long agentId, Long parentTaskId,
                            int isDeleted, String status, String title) {
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, result_summary,"
                        + " is_deleted, parent_task_id)"
                        + " VALUES (?, ?, ?, ?, ?, 'x', 'text', 'goal', '/tmp', ?, ?, ?, ?)",
                id, "v2a5-" + id, userId, agentId, title, status,
                "V2-A5 fixture run summary", isDeleted, parentTaskId);
    }

    private void insertRun(String id, long taskIdValue, String state, String endedReason,
                           LocalDateTime startedAt, LocalDateTime endedAt) {
        jdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                        + " ended_at, ended_reason, created_at, updated_at)"
                        + " VALUES (?, ?, 1, ?, ?, ?, ?, NOW(), NOW())",
                id, taskIdValue, state, Timestamp.valueOf(startedAt),
                Timestamp.valueOf(endedAt), endedReason);
    }

    private void deleteTask(long id) {
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_steps WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_slots WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", id);
        jdbc.update("DELETE FROM tasks WHERE id = ?", id);
    }

    /** run + 所属任务（仅 SELECT；顶层字段一并取回）。 */
    private static Map<String, Object> runRow(String runIdValue) {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT r.run_id, r.task_id, r.state AS run_state, r.attempt_no,"
                        + " r.started_at, r.ended_at, r.ended_reason,"
                        + " t.user_id, t.parent_task_id, t.agent_id, t.status,"
                        + " t.workspace_path, t.result_summary,"
                        + " a.name AS agent_name, p.agent_id AS parent_agent_id"
                        + " FROM task_runs r"
                        + " JOIN tasks t ON t.id = r.task_id"
                        + " LEFT JOIN tasks p ON p.id = t.parent_task_id"
                        + " LEFT JOIN agent_configs a ON a.id = t.agent_id"
                        + " WHERE r.run_id = ?", runIdValue);
        return rows.isEmpty() ? null : rows.get(0);
    }

    private static long count(String table) {
        Long value = jdbc.queryForObject("SELECT COUNT(*) FROM " + table, Long.class);
        return value == null ? 0L : value;
    }

    private static LocalDateTime toLocalDateTime(Object raw) {
        if (raw instanceof Timestamp timestamp) {
            return timestamp.toLocalDateTime();
        }
        return raw instanceof LocalDateTime localDateTime ? localDateTime : null;
    }

    private static long uniqueTaskId() {
        return 9_810_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_003L, 1_000_000_000L);
    }
}