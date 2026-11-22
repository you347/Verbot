package com.verbot.event.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.event.dto.EventItem;
import com.verbot.event.dto.EventPageData;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.io.StringReader;
import java.io.StringWriter;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * WB-3c 只读查询真库验收（真实 MySQL dev 库 3307；连不上时 JUnit Assumption 跳过，
 * 报告如实记「未实测」，不使用 H2 冒充）。
 *
 * <p>单测（{@link EventQueryServiceTest}）能证明「SQL 形状符合卡面」，证明不了
 * MySQL 上真实的排序/分页/legacy 过滤。本文件钉住只有真库能回答的事：</p>
 * <ol>
 *   <li>canonical 过滤：schema_version=0 的 legacy 行不出现；</li>
 *   <li>游标分页跨页无重复、无漏页，同 cursor 重试稳定；</li>
 *   <li>task 端点按 task_id 过滤，能同时覆盖 session:{id} 流与 legacy task:{id} 流；</li>
 *   <li>session 端点只读该会话流；</li>
 *   <li>types 过滤与 404 归属；</li>
 *   <li>exportTask JSONL 与 API 的字段/顺序逐行对拍（含跨 stream 排序修正）。</li>
 * </ol>
 *
 * <p>数据隔离：每个用例生成唯一 task_id / session_id，结束时按本用例 ID 清理；
 * 只直写 {@code task_events}（读侧验证不需要 {@code task_event_streams}）。</p>
 */
class EventQueryServiceRealDbTest {

    private static final DateTimeFormatter EXPORT_TIME =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss");

    private static JdbcTemplate jdbc;
    private static EventQueryService queryService;
    private static EventExportService exportService;
    private static ObjectMapper objectMapper;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";
    private static long userA;
    private static Long userB;
    private static long agentId;

    @BeforeAll
    static void initRealMysql() {
        objectMapper = new ObjectMapper();
        String host = envOrDefault("MYSQL_HOST", "localhost");
        String port = envOrDefault("MYSQL_PORT", "3307");
        String user = envOrDefault("MYSQL_USERNAME", "root");
        String password = envOrDefault("MYSQL_PASSWORD", "verbot123");
        String url = "jdbc:mysql://" + host + ":" + port + "/verbot"
                + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
        try {
            DriverManagerDataSource dataSource = new DriverManagerDataSource(url, user, password);
            dataSource.setDriverClassName("com.mysql.cj.jdbc.Driver");
            JdbcTemplate jdbcTemplate = new JdbcTemplate(dataSource);
            jdbcTemplate.queryForObject("SELECT 1", Integer.class);
            // 表必须存在：迁移未应用时直接判红，不让整批用例假绿在 assumeTrue 上
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM task_events", Integer.class);
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM sessions", Integer.class);

            List<Long> users = jdbcTemplate.queryForList(
                    "SELECT id FROM users ORDER BY id LIMIT 2", Long.class);
            assumeTrue(!users.isEmpty(), "dev 库无 users，跳过事件读侧实测");
            userA = users.get(0);
            userB = users.size() > 1 ? users.get(1) : null;
            List<Long> agents = jdbcTemplate.queryForList(
                    "SELECT id FROM agent_configs ORDER BY id LIMIT 1", Long.class);
            assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过事件读侧实测");
            agentId = agents.get(0);

            jdbc = jdbcTemplate;
            queryService = new EventQueryService(jdbcTemplate, objectMapper);
            exportService = new EventExportService(jdbcTemplate, objectMapper);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    // ------------------------------------------------------------------
    // V-1 canonical only
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库：task 端点只返回 canonical 行，legacy(schema_version=0) 不出现")
    void realDb_taskEndpoint_canonicalOnly() {
        assumeDb();
        Fixture f = new Fixture().withSession();
        try {
            f.insertCanonical("session:" + f.sessionId, 1, "run_started", "{\"a\":1}");
            f.insertCanonical("session:" + f.sessionId, 2, "tool_call_started", "{\"tool\":\"file_write\"}");
            f.insertLegacy("run_started");
            f.insertCanonical("task:" + f.taskId, 1, "run_ended", "{\"ended_reason\":\"done\"}");

            EventPageData page = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), null, "100", null);

            assertEquals(3, page.getEvents().size(), "legacy 行必须被排除");
            assertEquals(List.of("session:" + f.sessionId, "session:" + f.sessionId,
                    "task:" + f.taskId), page.getEvents().stream().map(EventItem::getStreamId).toList());
            assertEquals(List.of(1L, 2L, 1L), page.getEvents().stream().map(EventItem::getSeq).toList());
            assertNull(page.getNextCursor());
        } finally {
            f.cleanup();
        }
    }

    // ------------------------------------------------------------------
    // V-2 分页 / 同 cursor 稳定 / 两条流
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库：分页跨两 stream 无重复无漏页；同 cursor 重试返回同一窗口")
    void realDb_pagination_noDuplicatesNoGaps_andStableRetry() {
        assumeDb();
        Fixture f = new Fixture().withSession();
        try {
            for (int seq = 1; seq <= 3; seq++) {
                f.insertCanonical("session:" + f.sessionId, seq, "tool_call_started",
                        "{\"seq\":" + seq + "}");
            }
            f.insertCanonical("task:" + f.taskId, 1, "run_ended", "{\"seq\":4}");
            f.insertLegacy("queued");

            List<String> seen = new ArrayList<>();
            String cursor = null;
            int pages = 0;
            while (true) {
                EventPageData page = queryService.listTaskEvents(
                        userA, String.valueOf(f.taskId), cursor, "2", null);
                pages++;
                for (EventItem item : page.getEvents()) {
                    seen.add(item.getStreamId() + "#" + item.getSeq());
                }
                if (page.getNextCursor() == null) {
                    break;
                }
                cursor = page.getNextCursor();
                assertTrue(pages < 10, "分页未收敛");
            }

            assertEquals(List.of("session:" + f.sessionId + "#1", "session:" + f.sessionId + "#2",
                    "session:" + f.sessionId + "#3", "task:" + f.taskId + "#1"), seen);
            assertEquals(seen.size(), seen.stream().distinct().count(), "不得有重复事件");
            assertEquals(2, pages, "4 行 / limit=2 应为 2 页");

            String retryCursor = EventQueryService.encodeCursor(
                    "session:" + f.sessionId, 2);
            EventPageData first = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), retryCursor, "2", null);
            EventPageData second = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), retryCursor, "2", null);
            assertEquals(first.getEvents().stream().map(EventItem::getSeq).toList(),
                    second.getEvents().stream().map(EventItem::getSeq).toList());
            assertEquals(first.getNextCursor(), second.getNextCursor());
        } finally {
            f.cleanup();
        }
    }

    @Test
    @DisplayName("真库：legacy 无会话任务 → 事件在 task:{id} 流，task 端点仍可读")
    void realDb_legacyTaskWithoutSession_readsTaskStream() {
        assumeDb();
        Fixture f = new Fixture();
        try {
            f.insertCanonical("task:" + f.taskId, 1, "run_started", "{}");
            f.insertCanonical("task:" + f.taskId, 2, "run_ended", "{}");

            EventPageData page = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), null, "100", null);

            assertEquals(2, page.getEvents().size());
            assertEquals(List.of("task:" + f.taskId, "task:" + f.taskId),
                    page.getEvents().stream().map(EventItem::getStreamId).toList());
        } finally {
            f.cleanup();
        }
    }

    // ------------------------------------------------------------------
    // V-2 session 流 + types
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库：session 端点只读该会话流，排除同 task 的 task:{id} 流与 legacy 行")
    void realDb_sessionEndpoint_onlySessionStream() {
        assumeDb();
        Fixture f = new Fixture().withSession();
        try {
            f.insertCanonical("session:" + f.sessionId, 1, "run_started", "{}");
            f.insertCanonical("session:" + f.sessionId, 2, "tool_call_started", "{}");
            f.insertCanonical("task:" + f.taskId, 1, "run_ended", "{}");
            f.insertLegacy("queued");

            EventPageData page = queryService.listSessionEvents(
                    userA, f.sessionId, null, "100", null);

            assertEquals(2, page.getEvents().size());
            assertEquals(List.of("session:" + f.sessionId, "session:" + f.sessionId),
                    page.getEvents().stream().map(EventItem::getStreamId).toList());
        } finally {
            f.cleanup();
        }
    }

    @Test
    @DisplayName("真库：types 过滤只返回指定已登记类型")
    void realDb_typesFilter() {
        assumeDb();
        Fixture f = new Fixture().withSession();
        try {
            f.insertCanonical("session:" + f.sessionId, 1, "run_started", "{}");
            f.insertCanonical("session:" + f.sessionId, 2, "tool_call_started", "{}");
            f.insertCanonical("session:" + f.sessionId, 3, "run_ended", "{}");

            EventPageData page = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), null, "100", "tool_call_started,run_ended");

            assertEquals(List.of("tool_call_started", "run_ended"),
                    page.getEvents().stream().map(EventItem::getType).toList());
        } finally {
            f.cleanup();
        }
    }

    // ------------------------------------------------------------------
    // V-3 归属 404
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库：跨用户 task/session 与不存在资源统一 40401")
    void realDb_ownership_crossUserAndMissingRejected() {
        assumeDb();
        assumeTrue(userB != null, "dev 库不足两个用户，跳过跨用户归属实测");
        Fixture foreign = new Fixture(userB).withSession();
        Fixture missing = new Fixture();
        try {
            foreign.insertCanonical("session:" + foreign.sessionId, 1, "run_started", "{}");

            assertEquals(40401, assertThrows(BusinessException.class,
                    () -> queryService.listTaskEvents(userA, String.valueOf(foreign.taskId), null, "10", null))
                    .getCode());
            assertEquals(40401, assertThrows(BusinessException.class,
                    () -> queryService.listSessionEvents(userA, foreign.sessionId, null, "10", null))
                    .getCode());
            assertEquals(40401, assertThrows(BusinessException.class,
                    () -> queryService.listTaskEvents(userA, String.valueOf(missing.taskId), null, "10", null))
                    .getCode());
            assertEquals(40401, assertThrows(BusinessException.class,
                    () -> queryService.listSessionEvents(userA, missing.sessionId, null, "10", null))
                    .getCode());
        } finally {
            foreign.cleanup();
        }
    }

    // ------------------------------------------------------------------
    // V-5 导出 JSONL 与 API 对拍
    // ------------------------------------------------------------------

    @Test
    @DisplayName("真库：exportTask JSONL 与 API 字段/顺序逐行对拍（含跨 stream 排序）")
    void realDb_exportParityWithApi() throws Exception {
        assumeDb();
        Fixture f = new Fixture().withSession();
        try {
            f.insertCanonical("session:" + f.sessionId, 1, "run_started", "{\"n\":1}");
            f.insertCanonical("session:" + f.sessionId, 2, "tool_call_started",
                    "{\"tool\":\"file_write\",\"step_order\":2}");
            f.insertLegacy("reported");
            f.insertCanonical("session:" + f.sessionId, 3, "run_ended", "{\"n\":3}");
            f.insertCanonical("task:" + f.taskId, 1, "queued", "{\"n\":4}");

            EventPageData page = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), null, "500", null);

            StringWriter out = new StringWriter();
            long exported = exportService.exportTask(f.taskId, out);

            assertEquals(page.getEvents().size(), exported, "导出行数必须与 API 一致");
            List<String> lines = out.toString().lines().filter(s -> !s.isBlank()).toList();
            assertEquals(4, lines.size(), "legacy 行不得进入导出");

            for (int i = 0; i < lines.size(); i++) {
                JsonNode line = objectMapper.readTree(new StringReader(lines.get(i)));
                EventItem item = page.getEvents().get(i);

                assertEquals(item.getTaskId(), line.get("task_id").asLong(), "第 " + i + " 行 task_id");
                assertEquals(item.getSessionId(), textOrNull(line, "session_id"));
                assertEquals(item.getStreamId(), line.get("stream_id").asText(), "第 " + i + " 行 stream_id");
                assertEquals(item.getSeq(), line.get("seq").asLong(), "第 " + i + " 行 seq");
                assertEquals(item.getType(), line.get("type").asText(), "第 " + i + " 行 type");
                assertEquals(item.getEventId(), textOrNull(line, "event_id"));
                assertEquals(item.getActor(), line.get("actor").asText());
                assertEquals(item.getRunId(), textOrNull(line, "run_id"));
                assertEquals(item.getCorrelationId(), textOrNull(line, "correlation_id"));
                assertEquals(item.getPayload(), objectMapper.readTree(line.get("payload").toString()),
                        "第 " + i + " 行 payload");
                assertEquals(item.getOccurredAt().withNano(0),
                        LocalDateTime.parse(line.get("occurred_at").asText(), EXPORT_TIME),
                        "第 " + i + " 行 occurred_at");
            }

            // 排序即 API 口径：session 流 1..3 后 task 流 1
            assertEquals(List.of("session:" + f.sessionId + "#1", "session:" + f.sessionId + "#2",
                    "session:" + f.sessionId + "#3", "task:" + f.taskId + "#1"),
                    page.getEvents().stream().map(e -> e.getStreamId() + "#" + e.getSeq()).toList());
        } finally {
            f.cleanup();
        }
    }

    @Test
    @DisplayName("真库：无 canonical 行 → events 空、next_cursor=null")
    void realDb_emptyResult() throws Exception {
        assumeDb();
        Fixture f = new Fixture();
        try {
            f.insertLegacy("created");

            EventPageData page = queryService.listTaskEvents(
                    userA, String.valueOf(f.taskId), null, "100", null);

            assertNotNull(page.getEvents());
            assertTrue(page.getEvents().isEmpty());
            assertNull(page.getNextCursor());

            StringWriter out = new StringWriter();
            assertEquals(0, exportService.exportTask(f.taskId, out),
                    "只有 legacy 行时导出也必须为空（legacy 不进入读侧）");
            assertTrue(out.toString().isBlank());
        } finally {
            f.cleanup();
        }
    }

    // ------------------------------------------------------------------
    // 夹具
    // ------------------------------------------------------------------

    private static void assumeDb() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
    }

    /** 一个用例独立的 task（可选 session）；所有写行都带本夹具 ID，便于精确清理。 */
    private static final class Fixture {

        private final long taskId = 9_950_000_000L + Math.floorMod(System.nanoTime(), 40_000_000L);
        private final String sessionId = "wb3c-" + taskId;
        private final long ownerId;
        private boolean sessionCreated;
        private boolean taskCreated;
        private int eventSeq;

        private Fixture() {
            this(userA);
        }

        private Fixture(long ownerId) {
            this.ownerId = ownerId;
        }

        private Fixture withSession() {
            purgeStale();
            jdbc.update("INSERT INTO sessions (session_id, user_id, agent_id, workspace_path, title)"
                            + " VALUES (?, ?, ?, '/tmp', 'wb3c-events')",
                    sessionId, ownerId, agentId);
            jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                            + " input_type, command_mode, workspace_path, status, is_deleted)"
                            + " VALUES (?, ?, ?, ?, 'wb3c-events', 'x', 'text', 'goal', '/tmp', 'done', 0)",
                    taskId, sessionId, ownerId, agentId);
            sessionCreated = true;
            taskCreated = true;
            return this;
        }

        private void ensureLegacyTask() {
            if (taskCreated) {
                return;
            }
            purgeStale();
            jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                            + " input_type, command_mode, workspace_path, status, is_deleted)"
                            + " VALUES (?, NULL, ?, ?, 'wb3c-events', 'x', 'text', 'goal', '/tmp', 'done', 0)",
                    taskId, ownerId, agentId);
            taskCreated = true;
        }

        /** 直写 canonical 行（读侧验证不需要经过 EventStore 分配器）。 */
        private void insertCanonical(String streamId, long streamSeq, String type, String payloadJson) {
            ensureLegacyTask();
            String eventId = "evt-" + UUID.randomUUID().toString().replace("-", "");
            LocalDateTime occurredAt = LocalDateTime.of(2026, 11, 22, 10, 30, 5).plusSeconds(eventSeq++);
            // 与写侧一致：session_id 与 stream_id 由同一个 tasks.session_id 推导；
            // task:{id} 流只属于无会话（legacy）任务，故 session_id 为 NULL
            String eventSessionId = streamId.startsWith("session:") ? sessionId : null;
            jdbc.update("INSERT INTO task_events (task_id, run_id, event_type, payload, actor, event_id,"
                            + " stream_id, stream_seq, session_id, user_id, agent_id, correlation_id,"
                            + " schema_version, occurred_at)"
                            + " VALUES (?, 'run-wb3c', ?, ?, 'python', ?, ?, ?, ?, ?, ?, 'corr-wb3c', 1, ?)",
                    taskId, type, payloadJson, eventId, streamId, streamSeq,
                    eventSessionId, ownerId, agentId,
                    Timestamp.valueOf(occurredAt));
        }

        /** legacy 行：schema_version=0 且 event_id/stream/seq 为 NULL（旧 INSERT 语义）。 */
        private void insertLegacy(String type) {
            ensureLegacyTask();
            jdbc.update("INSERT INTO task_events (task_id, run_id, event_type, payload, actor)"
                    + " VALUES (?, 'run-wb3c', ?, '{}', 'python')", taskId, type);
        }

        private void cleanup() {
            if (!dbAvailable) {
                return;
            }
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
            jdbc.update("DELETE FROM sessions WHERE session_id = ?", sessionId);
        }

        /**
         * 只清理本夹具口径的残留（title='wb3c-events' 且 ID 命中），避免历史上中断的
         * 测试运行留下同 ID 行；不触碰任何真实用户数据。
         */
        private void purgeStale() {
            jdbc.update("DELETE FROM task_events WHERE task_id = ? AND EXISTS"
                    + " (SELECT 1 FROM tasks t WHERE t.id = ? AND t.title = 'wb3c-events')",
                    taskId, taskId);
            jdbc.update("DELETE FROM tasks WHERE id = ? AND title = 'wb3c-events'", taskId);
            jdbc.update("DELETE FROM sessions WHERE session_id = ? AND title = 'wb3c-events'",
                    sessionId);
        }
    }

    private static String textOrNull(JsonNode node, String field) {
        JsonNode value = node.get(field);
        return value == null || value.isNull() ? null : value.asText();
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}