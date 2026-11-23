package com.verbot.event.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.event.dto.EventItem;
import com.verbot.event.dto.EventPageData;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.fasterxml.jackson.annotation.JsonInclude;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.PropertyNamingStrategies;
import tools.jackson.databind.json.JsonMapper;

import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.sql.Timestamp;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link EventQueryService} 单元测试（WB-3c · W-D8）。
 *
 * <p>纯 Mockito，不连数据库、不启动 Spring：验证 canonical 过滤、task_id/session_id
 * 过滤、稳定排序、limit+1/next_cursor、游标推进无重复/无漏页、同游标重试稳定、
 * types/limit/after 边界 400、归属 404、空结果，以及 API 行与 JSONL 导出字段对拍。
 * 真库行为（MySQL 排序/唯一键/legacy 行）见 {@code EventQueryServiceRealDbTest}。</p>
 */
@ExtendWith(MockitoExtension.class)
class EventQueryServiceTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private final List<CapturedQuery> queries = new ArrayList<>();

    private final Deque<List<Map<String, Object>>> eventPages = new ArrayDeque<>();

    private EventQueryService service;

    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeEach
    void setUp() {
        service = new EventQueryService(jdbcTemplate, objectMapper);
        queries.clear();
        eventPages.clear();
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        stpUtilMock.when(StpUtil::getLoginIdAsLong).thenReturn(7L);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private record CapturedQuery(String sql, Object[] args) {
    }

    /**
     * 按 SQL 路由返回值：归属查询返回 ownerRows；游标 stream 存在性返回 hit；
     * 事件查询按调用顺序消费 eventPages（队列空则返回空页）。
     */
    @SafeVarargs
    private final void stub(List<Map<String, Object>> ownerRows, boolean streamExists,
                            List<Map<String, Object>>... pages) {
        eventPages.addAll(Arrays.asList(pages));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenAnswer(invocation -> {
            String sql = invocation.getArgument(0);
            Object[] raw = invocation.getArguments();
            Object[] args = raw.length == 2 && raw[1] instanceof Object[] array
                    ? array
                    : Arrays.copyOfRange(raw, 1, raw.length);
            queries.add(new CapturedQuery(sql, args));
            if (sql.startsWith("SELECT 1 FROM task_events")) {
                return streamExists ? List.of(Map.of("1", 1)) : List.of();
            }
            if (sql.contains("FROM task_events")) {
                return eventPages.isEmpty() ? List.of() : eventPages.poll();
            }
            return ownerRows;
        });
    }

    private CapturedQuery query(String sqlFragment) {
        return queries.stream()
                .filter(q -> q.sql().contains(sqlFragment))
                .findFirst()
                .orElseThrow(() -> new AssertionError("未执行包含 " + sqlFragment + " 的查询"));
    }

    private List<CapturedQuery> eventQueries() {
        return queries.stream()
                .filter(q -> q.sql().contains("FROM task_events"))
                .filter(q -> !q.sql().startsWith("SELECT 1 FROM task_events"))
                .toList();
    }

    private static Map<String, Object> ownerRow(long userId, int deleted) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("user_id", userId);
        row.put("is_deleted", deleted);
        return row;
    }

    private static Map<String, Object> eventRow(long id, String streamId, long seq, String type) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", id);
        row.put("task_id", 42L);
        row.put("run_id", "run-1");
        row.put("event_type", type);
        row.put("payload", "{\"step_order\":3,\"tool\":\"file_write\"}");
        row.put("actor", "python");
        row.put("event_id", "evt-0123456789abcdef0123456789abcdef");
        row.put("stream_id", streamId);
        row.put("stream_seq", seq);
        row.put("session_id", "s-1");
        row.put("agent_id", 5L);
        row.put("correlation_id", "corr-1");
        row.put("schema_version", 1);
        row.put("occurred_at", Timestamp.valueOf(LocalDateTime.of(2026, 11, 22, 10, 30, 5)));
        return row;
    }

    /** WB-7：带父归属派生列的事件行（run/父归属可为 null，模拟 legacy/顶层事件）。 */
    private static Map<String, Object> attributedEventRow(long id, String streamId, long seq,
                                                          String type, String runId,
                                                          Long parentTaskId, Long parentAgentId) {
        Map<String, Object> row = eventRow(id, streamId, seq, type);
        row.put("run_id", runId);
        row.put("parent_task_id", parentTaskId);
        row.put("parent_agent_id", parentAgentId);
        return row;
    }

    private static String b64(String raw) {
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(raw.getBytes(StandardCharsets.UTF_8));
    }

    // ------------------------------------------------------------------
    // 查询形状：canonical 过滤 / task_id / session 过滤 / 排序 / limit+1
    // ------------------------------------------------------------------

    @Test
    @DisplayName("任务查询：按 task_id 过滤、canonical only、稳定排序、默认 limit=100 多取 1 条")
    void taskQuery_usesTaskIdCanonicalFilterOrderAndLimitPlusOne() {
        stub(List.of(ownerRow(7L, 0)), true,
                List.of(eventRow(201, "session:s-1", 10, "run_started")));

        EventPageData page = service.listTaskEvents("42", null, null, null);

        assertEquals(1, page.getEvents().size());
        assertNull(page.getNextCursor());
        assertArrayEquals(new Object[]{42L}, query("FROM tasks").args());

        CapturedQuery events = query("FROM task_events");
        assertTrue(events.sql().contains("te.task_id = ?"), events.sql());
        assertTrue(events.sql().contains("schema_version >= 1"), events.sql());
        assertTrue(events.sql().contains("stream_seq IS NOT NULL"), events.sql());
        assertTrue(events.sql().contains(CanonicalEventSql.orderBy("te")), events.sql());
        // WB-7：join tasks（self + parent）派生父归属，写侧/payload 零改动
        assertTrue(events.sql().contains("LEFT JOIN tasks t ON t.id = te.task_id"), events.sql());
        assertTrue(events.sql().contains("LEFT JOIN tasks p ON p.id = t.parent_task_id"),
                events.sql());
        assertTrue(events.sql().contains("t.parent_task_id"), events.sql());
        assertTrue(events.sql().contains("p.agent_id AS parent_agent_id"), events.sql());
        assertTrue(events.sql().endsWith("LIMIT 101"), events.sql());
        assertFalse(events.sql().contains("session_id = ?"), "任务端点按 task_id 过滤，不按 session 过滤");
        assertArrayEquals(new Object[]{42L}, events.args());
        // 首页无游标：不查 stream 存在性
        assertFalse(queries.stream().anyMatch(q -> q.sql().startsWith("SELECT 1 FROM task_events")));
    }

    @Test
    @DisplayName("会话查询：session_id + stream_id 双过滤（对齐唯一索引）、limit 200 → 201")
    void sessionQuery_usesSessionAndStreamFilter() {
        stub(List.of(ownerRow(7L, 0)), true, List.of());

        service.listSessionEvents("s-1", null, "200", "");

        assertArrayEquals(new Object[]{"s-1"}, query("FROM sessions").args());
        CapturedQuery events = query("FROM task_events");
        assertTrue(events.sql().contains("te.session_id = ? AND te.stream_id = ?"), events.sql());
        assertTrue(events.sql().contains(CanonicalEventSql.orderBy("te")), events.sql());
        assertTrue(events.sql().endsWith("LIMIT 201"), events.sql());
        assertArrayEquals(new Object[]{"s-1", "session:s-1"}, events.args());
    }

    @Test
    @DisplayName("legacy 任务流：task:{id} 游标可用；任务端点不假设 stream 前缀")
    void taskCursor_supportsLegacyTaskStream() {
        String cursor = EventQueryService.encodeCursor("task:42", 5L);
        stub(List.of(ownerRow(7L, 0)), true,
                List.of(eventRow(301, "task:42", 6, "queued")));

        EventPageData page = service.listTaskEvents("42", cursor, "10", null);

        assertEquals(1, page.getEvents().size());
        assertEquals("task:42", page.getEvents().get(0).getStreamId());
        assertTrue(query("SELECT 1 FROM task_events").sql().contains("task_id = ? AND stream_id = ?"));
        CapturedQuery events = eventQueries().get(0);
        assertArrayEquals(new Object[]{42L, "task:42", "task:42", 5L}, events.args());
    }

    // ------------------------------------------------------------------
    // 游标推进：无重复 / 无漏页 / 同游标稳定
    // ------------------------------------------------------------------

    @Test
    @DisplayName("分页推进：3 页覆盖 5 行，无重复无漏页，next_cursor 链正确")
    void pagination_walksAllRowsWithoutDuplicatesOrGaps() {
        Map<String, Object> r1 = eventRow(1, "session:s-1", 1, "run_started");
        Map<String, Object> r2 = eventRow(2, "session:s-1", 2, "tool_call_started");
        Map<String, Object> r3 = eventRow(3, "session:s-1", 3, "tool_result_recorded");
        Map<String, Object> r4 = eventRow(4, "session:s-1", 4, "completion_decided");
        Map<String, Object> r5 = eventRow(5, "session:s-1", 5, "run_ended");
        stub(List.of(ownerRow(7L, 0)), true,
                List.of(r1, r2, r3),
                List.of(r3, r4, r5),
                List.of(r5));

        EventPageData page1 = service.listTaskEvents("42", null, "2", null);
        String cursor1 = page1.getNextCursor();
        assertEquals(List.of(1L, 2L), seqs(page1));
        assertEquals(new EventQueryService.EventCursor("session:s-1", 2L),
                EventQueryService.decodeCursor(cursor1));

        EventPageData page2 = service.listTaskEvents("42", cursor1, "2", null);
        String cursor2 = page2.getNextCursor();
        assertEquals(List.of(3L, 4L), seqs(page2));
        assertEquals(new EventQueryService.EventCursor("session:s-1", 4L),
                EventQueryService.decodeCursor(cursor2));

        EventPageData page3 = service.listTaskEvents("42", cursor2, "2", null);
        assertEquals(List.of(5L), seqs(page3));
        assertNull(page3.getNextCursor());

        List<Long> all = new ArrayList<>();
        all.addAll(seqs(page1));
        all.addAll(seqs(page2));
        all.addAll(seqs(page3));
        assertEquals(List.of(1L, 2L, 3L, 4L, 5L), all, "分页必须无重复、无漏页");

        CapturedQuery page2Query = eventQueries().get(1);
        assertTrue(page2Query.sql().contains(
                "AND (te.stream_id > ? OR (te.stream_id = ? AND te.stream_seq > ?))"),
                page2Query.sql());
        assertArrayEquals(new Object[]{42L, "session:s-1", "session:s-1", 2L}, page2Query.args());
    }

    @Test
    @DisplayName("同 cursor 重试：返回同一窗口与同一 next_cursor")
    void sameCursorTwice_returnsSameWindow() {
        List<Map<String, Object>> rows = List.of(
                eventRow(3, "session:s-1", 3, "tool_call_started"),
                eventRow(4, "session:s-1", 4, "tool_result_recorded"),
                eventRow(5, "session:s-1", 5, "run_ended"));
        stub(List.of(ownerRow(7L, 0)), true, rows, rows);
        String cursor = EventQueryService.encodeCursor("session:s-1", 2L);

        EventPageData first = service.listTaskEvents("42", cursor, "2", null);
        EventPageData second = service.listTaskEvents("42", cursor, "2", null);

        assertEquals(seqs(first), seqs(second));
        assertEquals(first.getNextCursor(), second.getNextCursor());
        assertArrayEquals(eventQueries().get(0).args(), eventQueries().get(1).args());
    }

    @Test
    @DisplayName("会话游标只推进 stream_seq，不重复下发上一页末条")
    void sessionCursor_advancesBySeq() {
        stub(List.of(ownerRow(7L, 0)), true,
                List.of(eventRow(2, "session:s-1", 2, "tool_call_started")));
        String cursor = EventQueryService.encodeCursor("session:s-1", 1L);

        service.listSessionEvents("s-1", cursor, "1", null);

        CapturedQuery events = query("FROM task_events");
        assertTrue(events.sql().contains("stream_seq > ?"), events.sql());
        assertArrayEquals(new Object[]{"s-1", "session:s-1", 1L}, events.args());
    }

    // ------------------------------------------------------------------
    // 参数边界 400
    // ------------------------------------------------------------------

    @Test
    @DisplayName("limit：0/501/非整数 → 40001；500 合法")
    void limitBounds() {
        stub(List.of(ownerRow(7L, 0)), true, List.of());

        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "0", null)).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "501", null)).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "abc", null)).getCode());

        service.listTaskEvents("42", null, "500", null);
        List<CapturedQuery> events = eventQueries();
        assertTrue(events.get(events.size() - 1).sql().endsWith("LIMIT 501"));
    }

    @Test
    @DisplayName("types：已登记类型进 IN 过滤并去重；未登记/空段 → 40001")
    void typesValidationAndFilter() {
        stub(List.of(ownerRow(7L, 0)), true, List.of());

        service.listTaskEvents("42", null, "10",
                "tool_call_started, permission_decided,tool_call_started");
        CapturedQuery events = query("FROM task_events");
        assertTrue(events.sql().contains("event_type IN (?, ?)"), events.sql());
        assertArrayEquals(new Object[]{42L, "tool_call_started", "permission_decided"}, events.args());

        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "10", "not_a_real_event")).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "10", "queued,,run_started")).getCode());
    }

    @Test
    @DisplayName("after：非法 base64/缺分隔/seq≤0/未知前缀/超长 → 40001")
    void invalidCursorsRejected() {
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor("not base64 !")).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor(b64("abc"))).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor(b64("session:s-1:0"))).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor(b64("session:s-1:-3"))).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor(b64("session:s-1:abc"))).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor(b64("unknown:s-1:1"))).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> EventQueryService.decodeCursor("A".repeat(513))).getCode());
    }

    @Test
    @DisplayName("伪造游标：stream 不属于该任务 → 40001，且不执行事件页查询")
    void forgedTaskCursor_rejected() {
        stub(List.of(ownerRow(7L, 0)), false);
        String forged = EventQueryService.encodeCursor("session:other", 3L);

        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", forged, "10", null)).getCode());
        assertTrue(eventQueries().isEmpty(), "游标校验失败后不得再查事件页");
    }

    @Test
    @DisplayName("伪造游标：会话端点只接受 session:{session_id} 流")
    void sessionCursor_foreignStreamRejected() {
        stub(List.of(ownerRow(7L, 0)), true);
        String foreign = EventQueryService.encodeCursor("session:other", 3L);

        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listSessionEvents("s-1", foreign, "10", null)).getCode());
        assertTrue(eventQueries().isEmpty());
    }

    // ------------------------------------------------------------------
    // 归属 404 / 未登录 401
    // ------------------------------------------------------------------

    @Test
    @DisplayName("归属：任务不存在/非本人/已软删统一 40401，且不查事件表")
    void taskOwnership_rejectsMissingForeignAndDeleted() {
        stub(List.of(), true);
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "10", null)).getCode());

        queries.clear();
        stub(List.of(ownerRow(8L, 0)), true);
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "10", null)).getCode());

        queries.clear();
        stub(List.of(ownerRow(7L, 1)), true);
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "10", null)).getCode());

        assertTrue(eventQueries().isEmpty());
    }

    @Test
    @DisplayName("归属：会话不存在/非本人/已软删统一 40401，且不查事件表")
    void sessionOwnership_rejectsMissingForeignAndDeleted() {
        stub(List.of(), true);
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listSessionEvents("s-1", null, "10", null)).getCode());

        queries.clear();
        stub(List.of(ownerRow(8L, 0)), true);
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listSessionEvents("s-1", null, "10", null)).getCode());

        queries.clear();
        stub(List.of(ownerRow(7L, 1)), true);
        assertEquals(40401, assertThrows(BusinessException.class,
                () -> service.listSessionEvents("s-1", null, "10", null)).getCode());

        assertTrue(eventQueries().isEmpty());
    }

    @Test
    @DisplayName("未登录：NotLoginException → 40101")
    void notLoggedIn_mapsTo40101() {
        stpUtilMock.when(StpUtil::getLoginIdAsLong)
                .thenThrow(new NotLoginException(NotLoginException.NOT_TOKEN, null, "login"));

        assertEquals(40101, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("42", null, "10", null)).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("task_id：非数字/非正数 → 40001")
    void taskIdValidation() {
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("abc", null, "10", null)).getCode());
        assertEquals(40001, assertThrows(BusinessException.class,
                () -> service.listTaskEvents("-1", null, "10", null)).getCode());
        verify(jdbcTemplate, never()).queryForList(anyString(), any(Object[].class));
    }

    // ------------------------------------------------------------------
    // WB-7 事件归属读侧派生
    // ------------------------------------------------------------------

    @Test
    @DisplayName("WB-7：child 事件带 agent_run_id(=run_id)/parent_task_id/parent_agent_id")
    void childEvent_derivesParentAttributionFromTaskJoin() {
        stub(List.of(ownerRow(7L, 0)), true, List.of(attributedEventRow(
                101, "session:s-1", 3, "tool_call_started", "run-child", 40L, 9L)));

        EventItem item = service.listTaskEvents("42", null, "10", null).getEvents().get(0);

        assertEquals("run-child", item.getRunId());
        assertEquals("run-child", item.getAgentRunId(), "agent_run_id 必须等于 run_id（D1）");
        assertEquals(40L, item.getParentTaskId());
        assertEquals(9L, item.getParentAgentId());
    }

    @Test
    @DisplayName("WB-7：顶层事件 parent 为 null；legacy 无 run 事件 agent_run_id=null（不伪造）")
    void parentAndLegacyEvents_keepNullAttribution() {
        stub(List.of(ownerRow(7L, 0)), true,
                List.of(attributedEventRow(102, "session:s-1", 1, "run_started",
                                "run-parent", null, null),
                        attributedEventRow(103, "session:s-1", 2, "created",
                                null, null, null)));

        List<EventItem> events = service.listTaskEvents("42", null, "10", null).getEvents();

        assertEquals("run-parent", events.get(0).getAgentRunId());
        assertNull(events.get(0).getParentTaskId());
        assertNull(events.get(0).getParentAgentId());
        assertNull(events.get(1).getRunId());
        assertNull(events.get(1).getAgentRunId(), "无 run 的 legacy 事件不得伪造 agent_run_id");
        assertNull(events.get(1).getParentTaskId());
        assertNull(events.get(1).getParentAgentId());
    }

    // ------------------------------------------------------------------
    // 空结果 / 字段映射 / 导出对拍 / JSON 形状
    // ------------------------------------------------------------------

    @Test
    @DisplayName("空结果：200 语义（无异常），events 空且 next_cursor=null")
    void emptyResult_hasNullCursor() {
        stub(List.of(ownerRow(7L, 0)), true);

        EventPageData page = service.listTaskEvents("42", null, "10", null);

        assertTrue(page.getEvents().isEmpty());
        assertNull(page.getNextCursor());
    }

    @Test
    @DisplayName("行映射与导出对拍：seq↔stream_seq、type↔event_type，payload/时间一致")
    void apiRowMatchesExportJsonl() throws Exception {
        Map<String, Object> row = eventRow(11, "session:s-1", 7, "run_started");
        stub(List.of(ownerRow(7L, 0)), true, List.of(row), List.of(row));

        EventItem item = service.listTaskEvents("42", null, "10", null).getEvents().get(0);

        EventExportService exportService = new EventExportService(jdbcTemplate, objectMapper);
        StringWriter out = new StringWriter();
        exportService.exportTask(42L, out);
        JsonNode line = objectMapper.readTree(out.toString().trim());

        assertEquals(line.get("task_id").asLong(), item.getTaskId());
        assertEquals(line.get("session_id").asText(), item.getSessionId());
        assertEquals(line.get("stream_id").asText(), item.getStreamId());
        assertEquals(line.get("seq").asLong(), item.getSeq());
        assertEquals(line.get("type").asText(), item.getType());
        assertEquals(line.get("event_id").asText(), item.getEventId());
        assertEquals(line.get("actor").asText(), item.getActor());
        assertEquals(line.get("run_id").asText(), item.getRunId());
        assertEquals(line.get("correlation_id").asText(), item.getCorrelationId());
        assertEquals("file_write", line.get("payload").get("tool").asText());
        assertTrue(item.getPayload() instanceof JsonNode);
        assertEquals("file_write", ((JsonNode) item.getPayload()).get("tool").asText());

        // 导出时间格式为 yyyy-MM-dd HH:mm:ss（毫秒截断），与 API LocalDateTime 同值
        LocalDateTime exportOccurredAt = LocalDateTime.parse(line.get("occurred_at").asText(),
                DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"));
        assertEquals(exportOccurredAt, item.getOccurredAt().withNano(0));
    }

    @Test
    @DisplayName("JSON 形状：next_cursor 在无更多时也输出 null（不被全局 non_null 吞掉）")
    void pageJson_keepsNullNextCursor() {
        JsonMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .changeDefaultPropertyInclusion(incl -> JsonInclude.Value.ALL_NON_NULL)
                .build();

        JsonNode json = mapper.readTree(mapper.writeValueAsString(
                new EventPageData(List.of(), null)));

        assertTrue(json.has("events"));
        assertTrue(json.get("events").isArray());
        assertTrue(json.has("next_cursor"), "next_cursor 键必须存在");
        assertTrue(json.get("next_cursor").isNull());
    }

    @Test
    @DisplayName("JSON 形状：事件字段按卡面顺序 snake_case 输出")
    void eventJson_fieldOrderAndNames() {
        JsonMapper mapper = JsonMapper.builder()
                .propertyNamingStrategy(PropertyNamingStrategies.SNAKE_CASE)
                .build();

        EventItem item = new EventItem();
        item.setEventId("evt-0123456789abcdef0123456789abcdef");
        item.setStreamId("session:s-1");
        item.setSeq(7L);
        item.setType("tool_call_started");
        item.setActor("python");
        item.setTaskId(42L);
        item.setSessionId("s-1");
        item.setRunId("run-1");
        item.setAgentRunId("run-1");
        item.setAgentId(5L);
        item.setParentTaskId(41L);
        item.setParentAgentId(9L);
        item.setCorrelationId("corr-1");
        item.setOccurredAt(LocalDateTime.of(2026, 11, 22, 12, 0));
        item.setPayload(objectMapper.readTree("{\"step_order\":3}"));

        JsonNode json = mapper.readTree(mapper.writeValueAsString(
                new EventPageData(List.of(item), null))).get("events").get(0);

        assertEquals(List.of("event_id", "stream_id", "seq", "type", "actor", "task_id",
                        "session_id", "run_id", "agent_run_id", "agent_id", "parent_task_id",
                        "parent_agent_id", "correlation_id", "occurred_at", "payload"),
                List.copyOf(json.propertyNames()));
        // WB-7 additive：既有字段语义不变，新增字段与 run_id/父归属一致
        assertEquals("run-1", json.get("agent_run_id").asText());
        assertEquals(41L, json.get("parent_task_id").asLong());
        assertEquals(9L, json.get("parent_agent_id").asLong());
    }

    private static List<Long> seqs(EventPageData page) {
        return page.getEvents().stream().map(EventItem::getSeq).toList();
    }
}