package com.verbot.agentrun.service;

import com.verbot.agentrun.dto.AgentRunItem;
import com.verbot.agentrun.dto.AgentRunListData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * WB-7 / V2-A5 真库只读验收：任务 AgentRun 读模型（自身 + 直接子任务 runs）。
 *
 * <p><b>隔离</b>：只连 {@code verbot_test}；不再依赖 dev 库历史 E2E 任务
 * {@code 10714171343/344/345}。每例自建 parent + 2 children（固定测试基线
 * user 1 / agent 1），每任务 1 条 run；ID 唯一，用后按子→父清理。</p>
 *
 * <p><b>只读纪律</b>：本文件只 SELECT；用例内用 COUNT 证明业务表行数不变。</p>
 */
class AgentRunQueryServiceRealDbTest {

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    private static JdbcTemplate jdbc;

    private static AgentRunQueryService agentRunService;

    private long parentId;

    private long childA;

    private long childB;

    private final List<Long> extraTaskIds = new ArrayList<>();

    @BeforeAll
    static void initRealMysql() {
        RealDbTestSupport.assumeAvailable();
        jdbc = RealDbTestSupport.jdbcTemplate();
        agentRunService = new AgentRunQueryService(jdbc);
    }

    @BeforeEach
    void fixture() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        long agentId = RealDbTestSupport.BASELINE_AGENT_ID;
        parentId = uniqueTaskId();
        childA = uniqueTaskId();
        childB = uniqueTaskId();
        insertTask(parentId, owner, agentId, null, 0, "done", "v2a5-run-list-parent",
                "V2-A5 parent summary");
        insertTask(childA, owner, agentId, parentId, 0, "error", "v2a5-run-list-child-a",
                "V2-A5 child A summary");
        insertTask(childB, owner, agentId, parentId, 0, "cancelled", "v2a5-run-list-child-b",
                null);
        insertRun(parentId, "completed");
        insertRun(childA, "error");
        insertRun(childB, "cancelled");
    }

    @AfterEach
    void cleanup() {
        for (Long id : extraTaskIds) {
            deleteTask(id);
        }
        extraTaskIds.clear();
        deleteTask(childA);
        deleteTask(childB);
        deleteTask(parentId);
    }

    @Test
    @DisplayName("真库：自身 run + 子任务 runs，父子/agent/run_id 与 DB 一致且顺序稳定")
    void realDb_taskAgentRunProjection() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");
        long agentsBefore = count("agent_configs");
        long eventsBefore = count("task_events");

        AgentRunListData data = agentRunService.listAgentRuns(owner, String.valueOf(parentId));
        List<AgentRunItem> runs = data.getRuns();

        List<Long> expectedTaskIds = new ArrayList<>();
        expectedTaskIds.add(parentId);
        expectedTaskIds.addAll(jdbc.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id = ? AND is_deleted = 0 ORDER BY id ASC",
                Long.class, parentId));
        assertEquals(List.of(parentId, childA, childB), expectedTaskIds);

        List<String> expectedKeys = new ArrayList<>();
        for (Long taskId : expectedTaskIds) {
            for (Map<String, Object> run : jdbc.queryForList(
                    "SELECT run_id, attempt_no FROM task_runs WHERE task_id = ?"
                            + " ORDER BY attempt_no ASC, id ASC", taskId)) {
                expectedKeys.add(taskId + "#" + run.get("run_id") + "#" + run.get("attempt_no"));
            }
        }
        List<String> actualKeys = runs.stream()
                .map(r -> r.getTaskId() + "#" + r.getAgentRunId() + "#" + r.getAttemptNo())
                .toList();
        assertEquals(expectedKeys, actualKeys, "读模型行集合/顺序必须与 DB 反查一致");

        assertRunMatchesDb(runs, parentId, null, null);
        assertRunMatchesDb(runs, childA, parentId, RealDbTestSupport.BASELINE_AGENT_ID);
        assertRunMatchesDb(runs, childB, parentId, RealDbTestSupport.BASELINE_AGENT_ID);

        List<Long> orderedTaskIds = runs.stream().map(AgentRunItem::getTaskId).distinct().toList();
        assertEquals(parentId, orderedTaskIds.get(0), "自身 run 必须排在最前");
        assertEquals(List.of(childA, childB), orderedTaskIds.subList(1, orderedTaskIds.size()));

        assertEquals(tasksBefore, count("tasks"));
        assertEquals(runsBefore, count("task_runs"));
        assertEquals(agentsBefore, count("agent_configs"));
        assertEquals(eventsBefore, count("task_events"));
        System.out.printf("V2-A5 run list: parent=%d runs=%d order=%s%n",
                parentId, runs.size(), actualKeys);
    }

    private static void assertRunMatchesDb(List<AgentRunItem> runs, long taskId,
                                           Long expectedParentTaskId, Long expectedParentAgentId) {
        AgentRunItem item = runs.stream()
                .filter(r -> r.getTaskId() == taskId)
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少 task " + taskId + " 的 run"));
        Map<String, Object> task = taskRow(taskId);
        Map<String, Object> run = jdbc.queryForMap(
                "SELECT run_id, attempt_no, state, started_at, ended_at, ended_reason"
                        + " FROM task_runs WHERE task_id = ? ORDER BY attempt_no ASC, id ASC LIMIT 1",
                taskId);
        Map<String, Object> agent = jdbc.queryForMap(
                "SELECT name FROM agent_configs WHERE id = ?", task.get("agent_id"));

        assertEquals(String.valueOf(run.get("run_id")), item.getAgentRunId());
        assertEquals(((Number) run.get("attempt_no")).intValue(), item.getAttemptNo());
        assertEquals(run.get("state"), item.getRunState());
        assertEquals(run.get("ended_reason"), item.getEndedReason());
        assertEquals(toLocalDateTime(run.get("started_at")), item.getStartedAt());
        assertEquals(toLocalDateTime(run.get("ended_at")), item.getEndedAt());
        assertEquals(task.get("status"), item.getStatus());
        assertEquals(((Number) task.get("agent_id")).longValue(), item.getAgentId());
        assertEquals(agent.get("name"), item.getAgentName());
        assertEquals(task.get("workspace_path"), item.getWorkspacePath());
        assertEquals(task.get("result_summary"), item.getSummary());
        assertEquals(expectedParentTaskId, item.getParentTaskId());
        assertEquals(expectedParentAgentId, item.getParentAgentId());
    }

    @Test
    @DisplayName("真库：跨用户/不存在/软删任务统一 40401")
    void realDb_ownership_404() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        long other = RealDbTestSupport.OTHER_USER_ID;
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> agentRunService.listAgentRuns(other,
                                String.valueOf(parentId))).getCode());

        long missing = uniqueTaskId();
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> agentRunService.listAgentRuns(owner, String.valueOf(missing))).getCode());

        long deletedId = uniqueTaskId();
        extraTaskIds.add(deletedId);
        insertTask(deletedId, owner, RealDbTestSupport.BASELINE_AGENT_ID, null, 1, "done",
                "v2a5-run-list-deleted", null);
        assertEquals(ResultCode.NOT_FOUND.getCode(),
                assertThrows(BusinessException.class,
                        () -> agentRunService.listAgentRuns(owner,
                                String.valueOf(deletedId))).getCode());
    }

    @Test
    @DisplayName("真库 legacy：无 run 的任务返回空数组（不伪造占位）")
    void realDb_legacyTaskWithoutRun_emptyList() {
        long legacyId = uniqueTaskId();
        extraTaskIds.add(legacyId);
        insertTask(legacyId, RealDbTestSupport.BASELINE_USER_ID,
                RealDbTestSupport.BASELINE_AGENT_ID, null, 0, "created",
                "v2a5-run-list-legacy", null);

        AgentRunListData data = agentRunService.listAgentRuns(
                RealDbTestSupport.BASELINE_USER_ID, String.valueOf(legacyId));

        assertNotNull(data.getRuns());
        assertTrue(data.getRuns().isEmpty(), "无 run 的 legacy 任务不得出现伪造 run 行");
    }

    // ------------------------------------------------------------------
    // 夹具 / 清理
    // ------------------------------------------------------------------

    private void insertTask(long id, long userId, long agentId, Long parentTaskId,
                            int isDeleted, String status, String title, String summary) {
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, result_summary,"
                        + " is_deleted, parent_task_id)"
                        + " VALUES (?, ?, ?, ?, ?, 'x', 'text', 'goal', '/tmp', ?, ?, ?, ?)",
                id, "v2a5-" + id, userId, agentId, title, status, summary, isDeleted, parentTaskId);
    }

    private void insertRun(long taskIdValue, String endedReason) {
        jdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at,"
                        + " ended_at, ended_reason, created_at, updated_at)"
                        + " VALUES (?, ?, 1, 'ended', ?, ?, ?, NOW(), NOW())",
                UUID.randomUUID().toString(), taskIdValue,
                Timestamp.valueOf(LocalDateTime.now().minusMinutes(3)),
                Timestamp.valueOf(LocalDateTime.now().minusMinutes(2)), endedReason);
    }

    private void deleteTask(long id) {
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_steps WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_slots WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", id);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", id);
        jdbc.update("DELETE FROM tasks WHERE id = ?", id);
    }

    private static Map<String, Object> taskRow(long taskId) {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT id, user_id, agent_id, parent_task_id, status, workspace_path,"
                        + " result_summary, is_deleted FROM tasks WHERE id = ?", taskId);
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
        return 9_820_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_033L, 1_000_000_000L);
    }
}