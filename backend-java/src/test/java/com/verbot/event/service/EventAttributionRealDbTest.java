package com.verbot.event.service;

import com.verbot.event.dto.EventItem;
import com.verbot.event.dto.EventPageData;
import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * WB-7 V-3 / V2-A5 事件归属真库验收（只连 {@code verbot_test}）。
 *
 * <p>不再依赖 dev 库 E2E 任务 10714171343；每例自建父任务 + 2 子任务，直写
 * canonical 事件（schema_version=1 + stream_id/seq）与 legacy 行（无 run_id），
 * 断言父/子事件的 {@code parent_task_id / parent_agent_id / agent_run_id} 派生口径。</p>
 *
 * <p><b>只读纪律</b>：业务查询只走 {@link EventQueryService} SELECT；fixture 行用后清理。</p>
 */
class EventAttributionRealDbTest {

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    private static JdbcTemplate jdbc;

    private static EventQueryService queryService;

    private long parentId;

    private long childA;

    private long childB;

    private String parentRunId;

    private String childRunA;

    private String childRunB;

    @BeforeAll
    static void initRealMysql() {
        RealDbTestSupport.assumeAvailable();
        jdbc = RealDbTestSupport.jdbcTemplate();
        queryService = new EventQueryService(jdbc, new ObjectMapper());
    }

    @BeforeEach
    void fixture() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        long agentId = RealDbTestSupport.BASELINE_AGENT_ID;
        parentId = uniqueTaskId();
        childA = uniqueTaskId();
        childB = uniqueTaskId();
        parentRunId = UUID.randomUUID().toString();
        childRunA = UUID.randomUUID().toString();
        childRunB = UUID.randomUUID().toString();

        insertTask(parentId, owner, agentId, null, "v2a5-events-parent");
        insertTask(childA, owner, agentId, parentId, "v2a5-events-child-a");
        insertTask(childB, owner, agentId, parentId, "v2a5-events-child-b");

        insertCanonical(parentId, parentRunId, "task:" + parentId, 1, "run_started");
        // 子任务同时含 canonical run 事件与无 run_id 的运营事件（legacy），验证不伪造
        insertLegacy(childA, "created");
        insertCanonical(childA, childRunA, "task:" + childA, 1, "run_started");
        insertLegacy(childB, "created");
        insertCanonical(childB, childRunB, "task:" + childB, 1, "run_ended");
    }

    @AfterEach
    void cleanup() {
        for (long taskId : new long[]{childA, childB, parentId}) {
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        }
    }

    @Test
    @DisplayName("真库 V-3：子任务事件带 parent/agent_run_id；父事件 parent 为 null；legacy 不伪造")
    void realDb_eventAttribution() {
        long owner = RealDbTestSupport.BASELINE_USER_ID;
        long parentAgentId = RealDbTestSupport.BASELINE_AGENT_ID;

        EventPageData parentPage = queryService.listTaskEvents(
                owner, String.valueOf(parentId), null, "500", null);
        assertTrue(!parentPage.getEvents().isEmpty(), "父任务应已有 canonical 事件");
        boolean parentHasRunEvent = false;
        for (EventItem event : parentPage.getEvents()) {
            assertNull(event.getParentTaskId(), "父任务事件 parent_task_id 必须为 null");
            assertNull(event.getParentAgentId(), "父任务事件 parent_agent_id 必须为 null");
            assertEquals(event.getRunId(), event.getAgentRunId(),
                    "agent_run_id 必须镜像 run_id（父任务事件）");
            parentHasRunEvent |= event.getRunId() != null;
        }
        assertTrue(parentHasRunEvent, "父任务事件应含带 run_id 的 run_* 事件");

        for (long childId : new long[]{childA, childB}) {
            EventPageData page = queryService.listTaskEvents(
                    owner, String.valueOf(childId), null, "500", null);
            assertTrue(!page.getEvents().isEmpty(), "子任务 " + childId + " 应已有 canonical 事件");
            boolean sawLegacyNoRun = false;
            boolean sawRunEvent = false;
            for (EventItem event : page.getEvents()) {
                assertEquals(parentId, event.getParentTaskId(),
                        "子任务事件 parent_task_id 必须由 tasks 读侧派生（task " + childId + "）");
                assertEquals(parentAgentId, event.getParentAgentId(),
                        "子任务事件 parent_agent_id 必须取父任务 agent（task " + childId + "）");
                assertEquals(event.getRunId(), event.getAgentRunId(),
                        "agent_run_id 必须镜像 run_id（task " + childId + "）");
                if (event.getRunId() == null) {
                    sawLegacyNoRun = true;
                    assertNull(event.getAgentRunId(), "无 run 事件不得伪造 agent_run_id");
                }
                else {
                    sawRunEvent = true;
                }
            }
            assertTrue(sawLegacyNoRun,
                    "子任务事件应含无 run_id 的运营事件（如 created），验证不伪造");
            assertTrue(sawRunEvent, "子任务事件应含带 run_id 的 canonical 事件");
            System.out.printf("V2-A5 events: task=%d count=%d%n", childId, page.getEvents().size());
        }
    }

    // ------------------------------------------------------------------
    // 夹具 / 清理
    // ------------------------------------------------------------------

    private void insertTask(long id, long userId, long agentId, Long parentTaskId, String title) {
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, parent_task_id)"
                        + " VALUES (?, ?, ?, ?, ?, 'x', 'text', 'goal', '/tmp', 'done', ?)",
                id, "v2a5-" + id, userId, agentId, title, parentTaskId);
    }

    private void insertCanonical(long taskId, String runId, String streamId, long seq,
                                 String eventType) {
        jdbc.update("INSERT INTO task_events (task_id, run_id, event_type, payload, actor,"
                        + " event_id, stream_id, stream_seq, user_id, agent_id, schema_version,"
                        + " occurred_at)"
                        + " VALUES (?, ?, ?, '{}', 'python', ?, ?, ?, ?, ?, 1, ?)",
                taskId, runId, eventType, "evt-" + UUID.randomUUID().toString().replace("-", ""),
                streamId, seq, RealDbTestSupport.BASELINE_USER_ID,
                RealDbTestSupport.BASELINE_AGENT_ID,
                Timestamp.valueOf(LocalDateTime.now().minusSeconds(5)));
    }

    private void insertLegacy(long taskId, String eventType) {
        // canonical 的「无 run」运营事件（如 created）：schema_version=1 但 run_id 为 NULL，
        // 用于证明 agent_run_id 不会被伪造。
        jdbc.update("INSERT INTO task_events (task_id, run_id, event_type, payload, actor,"
                        + " event_id, stream_id, stream_seq, user_id, agent_id, schema_version,"
                        + " occurred_at)"
                        + " VALUES (?, NULL, ?, '{}', 'system', ?, ?, ?, ?, ?, 1, ?)",
                taskId, eventType, "evt-" + UUID.randomUUID().toString().replace("-", ""),
                "task:" + taskId, 2, RealDbTestSupport.BASELINE_USER_ID,
                RealDbTestSupport.BASELINE_AGENT_ID,
                Timestamp.valueOf(LocalDateTime.now().minusSeconds(4)));
    }

    private static long uniqueTaskId() {
        return 9_830_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_033L, 1_000_000_000L);
    }
}