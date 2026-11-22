package com.verbot.event.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ResultSetExtractor;
import org.springframework.test.util.ReflectionTestUtils;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.atLeastOnce;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * {@link EventStore} 单元测试（WB-3b）：event_id 计算、stream_seq 分配、幂等吸收、逻辑回滚。
 *
 * <p>纯 Mockito，不连数据库；{@code JdbcTemplate.update(String, Object...)} 是可变参数，
 * 参数断言统一用 {@link ArgumentCaptor}{@code <Object[]>} 整体捕获后再取下标。</p>
 */
@ExtendWith(MockitoExtension.class)
class EventStoreTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    private EventStore newStore() {
        return new EventStore(jdbcTemplate);
    }

    private static EventStore.TaskScope scope() {
        return new EventStore.TaskScope(42L, "s-1", 1L, 5L);
    }

    private EventStore.AppendCommand command(String eventType, String semanticKey) {
        return new EventStore.AppendCommand(scope(), "python", eventType, "{\"k\":1}",
                "python", "run-1", "corr-1", null, semanticKey, LocalDateTime.now());
    }

    @SuppressWarnings("unchecked")
    private void stubStreamSeq(Long current) {
        when(jdbcTemplate.query(anyString(), any(ResultSetExtractor.class), any(Object[].class)))
                .thenAnswer(invocation -> {
                    String sql = invocation.getArgument(0);
                    if (sql.contains("FROM task_event_streams")) {
                        return current;
                    }
                    if (sql.contains("FROM tasks")) {
                        return new EventStore.TaskScope(42L, "s-1", 1L, 5L);
                    }
                    return null;
                });
    }

    /** 捕获所有可变参数更新，返回指定 SQL 片段对应的参数数组。 */
    private List<Object[]> capturedUpdates(String sqlFragment) {
        ArgumentCaptor<String> sql = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object[]> args = ArgumentCaptor.forClass(Object[].class);
        verify(jdbcTemplate, atLeastOnce()).update(sql.capture(), args.capture());
        List<Object[]> matched = new ArrayList<>();
        List<String> sqls = sql.getAllValues();
        List<Object[]> rows = args.getAllValues();
        for (int i = 0; i < sqls.size(); i++) {
            if (sqls.get(i).contains(sqlFragment)) {
                matched.add(rows.get(i));
            }
        }
        return matched;
    }

    @Test
    @DisplayName("event_id：evt-+32hex，稳定（同输入同输出）且随 semantic_key 变化")
    void computeEventId_isStable() {
        String a = EventStore.computeEventId("python", "permission_decided", "permission:42:req-1:decided");
        String b = EventStore.computeEventId("python", "permission_decided", "permission:42:req-1:decided");
        String c = EventStore.computeEventId("python", "permission_decided", "permission:42:req-2:decided");

        assertEquals(a, b);
        assertTrue(a.matches("evt-[0-9a-f]{32}"), a);
        assertEquals(36, a.length());
        assertFalse(a.equals(c));
    }

    @Test
    @DisplayName("首事件：计数器行不存在 → INSERT(next_seq=1)，seq=1，event_id 由语义键生成")
    void append_firstEvent_createsCounter() {
        stubStreamSeq(null);
        EventStore store = newStore();

        EventStore.AppendResult result = store.append(
                command("run_started", "task:42:run:run-1:started"));

        assertEquals(1L, result.streamSeq());
        assertEquals("session:s-1", result.streamId());
        assertFalse(result.duplicate());
        assertNotNull(result.eventId());

        verify(jdbcTemplate).update(contains("INSERT INTO task_event_streams"), eq("session:s-1"));

        List<Object[]> inserts = capturedUpdates("INSERT INTO task_events");
        assertEquals(1, inserts.size());
        Object[] row = inserts.get(0);
        assertEquals(42L, row[0]);          // task_id
        assertEquals("run-1", row[1]);      // run_id
        assertEquals("run_started", row[2]); // event_type
        assertEquals("{\"k\":1}", row[3]);  // payload
        assertEquals("python", row[4]);     // actor
        assertEquals(result.eventId(), row[5]);
        assertEquals("session:s-1", row[6]);
        assertEquals(1L, row[7]);           // stream_seq
        assertEquals("s-1", row[8]);
        assertEquals(1L, row[9]);
        assertEquals(5L, row[10]);
        assertEquals("corr-1", row[11]);
        assertEquals(1, row[12]);           // schema_version
    }

    @Test
    @DisplayName("计数器已存在：next_seq+1 分配 seq 并回写计数器")
    void append_existingCounter_increments() {
        stubStreamSeq(5L);
        EventStore store = newStore();

        EventStore.AppendResult result = store.append(
                command("run_started", "task:42:run:run-1:started"));

        assertEquals(6L, result.streamSeq());
        List<Object[]> updates = capturedUpdates("UPDATE task_event_streams");
        assertEquals(1, updates.size());
        assertEquals(6L, updates.get(0)[0]);
        assertEquals("session:s-1", updates.get(0)[1]);
    }

    @Test
    @DisplayName("重复 event_id：捕获 DuplicateKeyException 后读回已有行，按 duplicate 返回（不回滚）")
    void append_duplicateEventId_returnsExisting() {
        EventStore.AppendResult existing =
                new EventStore.AppendResult("evt-0123456789abcdef0123456789abcdef", "session:s-1", 3L, true);
        when(jdbcTemplate.query(anyString(), any(ResultSetExtractor.class), any(Object[].class)))
                .thenAnswer(invocation -> {
                    String sql = invocation.getArgument(0);
                    if (sql.contains("FROM task_events")) {
                        return existing;
                    }
                    return 10L;
                });
        org.mockito.Mockito.lenient()
                .when(jdbcTemplate.update(contains("INSERT INTO task_events"), any(Object[].class)))
                .thenThrow(new DuplicateKeyException("uk_task_events_event_id"));
        EventStore store = newStore();

        EventStore.AppendResult result = store.append(
                command("run_started", "task:42:run:run-1:started"));

        assertTrue(result.duplicate());
        assertEquals(3L, result.streamSeq());
        assertEquals(existing.eventId(), result.eventId());
    }

    @Test
    @DisplayName("逻辑回滚：envelope=false → 只写旧 5 列，不分配 seq/event_id")
    void append_envelopeDisabled_writesLegacyRow() {
        EventStore store = newStore();
        ReflectionTestUtils.setField(store, "envelopeEnabled", false);

        EventStore.AppendResult result = store.append(command("run_started", null));

        assertNull(result.eventId());
        assertNull(result.streamId());
        assertEquals(0L, result.streamSeq());
        List<Object[]> inserts = capturedUpdates("INSERT INTO task_events");
        assertEquals(1, inserts.size());
        Object[] row = inserts.get(0);
        assertEquals(42L, row[0]);
        assertEquals("run-1", row[1]);
        assertEquals("run_started", row[2]);
        assertEquals("{\"k\":1}", row[3]);
        assertEquals("python", row[4]);
        assertEquals(5, row.length, "逻辑回滚只写旧 5 列");
    }

    @Test
    @DisplayName("TaskScope.streamId：有会话走 session:，legacy 无会话退化 task:")
    void taskScope_streamId() {
        assertEquals("session:s-1", scope().streamId());
        assertEquals("task:42", new EventStore.TaskScope(42L, null, null, null).streamId());
        assertEquals("task:42", new EventStore.TaskScope(42L, "  ", null, null).streamId());
    }

    @Test
    @DisplayName("业务事件：semantic_key 为空时不生成 event_id，但 envelope 列照写")
    void appendBusinessEvent_withoutSemanticKey_hasNoEventId() {
        stubStreamSeq(0L);
        EventStore store = newStore();

        EventStore.AppendResult result = store.appendBusinessEvent(new EventStore.BusinessEvent(
                42L, null, "queued", "{\"reason\":\"no_slot\"}", "system", null, null, LocalDateTime.now()));

        assertNull(result.eventId());
        assertEquals(1L, result.streamSeq());
        List<Object[]> inserts = capturedUpdates("INSERT INTO task_events");
        assertEquals(1, inserts.size());
        Object[] row = inserts.get(0);
        assertEquals(42L, row[0]);
        assertNull(row[1]);
        assertEquals("queued", row[2]);
        assertEquals("{\"reason\":\"no_slot\"}", row[3]);
        assertEquals("system", row[4]);
        assertNull(row[5]);
        assertEquals("session:s-1", row[6]);
        assertEquals(1L, row[7]);
        assertEquals("s-1", row[8]);
        assertEquals(1L, row[9]);
        assertEquals(5L, row[10]);
        assertNull(row[11]);
        assertEquals(1, row[12]);
    }
}