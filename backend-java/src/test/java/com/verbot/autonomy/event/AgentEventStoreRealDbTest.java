package com.verbot.autonomy.event;

import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link AgentEventStore} RealDb 测试（K-EVENT）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖：已登记事件落 {@code agent_events} / 按 {@code user_id} 隔离 / 语义键幂等吸收 /
 * 未登记事件名与超长 payload 拒绝 / 业务事务回滚时事件一并回滚 / {@code task_events} 零写入。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例前清空
 * user_id∈{1,2} 的 {@code agent_events} 与历史残留哨兵 task_id=0 行；不触碰其它业务行。</p>
 */
class AgentEventStoreRealDbTest {

    private static final long USER = RealDbTestSupport.BASELINE_USER_ID;

    private static final long OTHER_USER = RealDbTestSupport.OTHER_USER_ID;

    private static JdbcTemplate jdbc;

    private static AgentEventStore store;

    private static TransactionTemplate tx;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            jdbc = RealDbTestSupport.jdbcTemplate();
            store = new AgentEventStore(jdbc);
            tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanup() {
        if (dbAvailable) {
            cleanRows();
        }
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        cleanRows();
    }

    private static void cleanRows() {
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'goal_%'");
        jdbc.update("DELETE FROM task_event_streams WHERE stream_id = ?", "task:0");
    }

    @Test
    @DisplayName("写入：已登记事件落 agent_events，user_id/关联列/semantic_key/payload 正确")
    void appendsKnownEventWithOwnership() {
        boolean inserted = tx.execute(status -> store.append(USER, "goal_created",
                "{\"goal_id\":11,\"status\":\"active\"}", "goal:11:created", 11L, 22L, 33L));

        assertTrue(Boolean.TRUE.equals(inserted));
        Map<String, Object> row = jdbc.queryForMap(
                "SELECT user_id, event_type, goal_id, inbox_id, outbox_id, payload_json,"
                        + " semantic_key FROM agent_events WHERE event_type = 'goal_created'");
        assertEquals(USER, ((Number) row.get("user_id")).longValue());
        assertEquals("goal_created", row.get("event_type"));
        assertEquals(11L, ((Number) row.get("goal_id")).longValue());
        assertEquals(22L, ((Number) row.get("inbox_id")).longValue());
        assertEquals(33L, ((Number) row.get("outbox_id")).longValue());
        assertEquals("goal:11:created", row.get("semantic_key"));
        assertEquals(11, jdbc.queryForObject("SELECT JSON_EXTRACT(payload_json, '$.goal_id')"
                + " FROM agent_events", Integer.class));

        // 可空关联列：只带 outbox 的事件 goal_id/inbox_id 为 NULL
        tx.execute(status -> store.append(USER, "outbox_queued",
                "{\"outbox_id\":7}", "outbox:7:queued", null, null, 7L));
        Map<String, Object> outboxRow = jdbc.queryForMap(
                "SELECT goal_id, inbox_id, outbox_id FROM agent_events"
                        + " WHERE event_type = 'outbox_queued'");
        assertNull(outboxRow.get("goal_id"));
        assertNull(outboxRow.get("inbox_id"));
        assertEquals(7L, ((Number) outboxRow.get("outbox_id")).longValue());

        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id = 0", Long.class),
                "agent_events 写入不得触碰 task_events 哨兵");
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_event_streams WHERE stream_id = 'task:0'", Long.class));
    }

    @Test
    @DisplayName("隔离：同语义键跨用户各自落一行；同用户重复投递被吸收")
    void userIsolationAndSemanticIdempotency() {
        assertTrue(Boolean.TRUE.equals(tx.execute(status -> store.append(USER, "goal_created",
                "{\"goal_id\":1}", "goal:1:created", 1L, null, null))));
        assertFalse(Boolean.TRUE.equals(tx.execute(status -> store.append(USER, "goal_created",
                "{\"goal_id\":1}", "goal:1:created", 1L, null, null))),
                "同用户同语义键重复投递应被吸收");
        assertEquals(1L, count(USER));

        assertTrue(Boolean.TRUE.equals(tx.execute(status -> store.append(OTHER_USER,
                "goal_created", "{\"goal_id\":1}", "goal:1:created", 1L, null, null))),
                "不同用户同语义键必须各自隔离落行");
        assertEquals(1L, count(OTHER_USER));
        assertEquals(1L, count(USER), "他人写入不影响本人流");
        assertEquals(2L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE event_type = 'goal_created'"
                        + " AND semantic_key = 'goal:1:created'", Long.class));
    }

    @Test
    @DisplayName("拒绝：未登记事件名 / 超长 payload / 非法 id，均不落行")
    void rejectsInvalidInput() {
        assertThrows(IllegalArgumentException.class, () -> store.append(USER, "goal_unknown",
                "{}", "goal:1:unknown", 1L, null, null));
        assertThrows(IllegalArgumentException.class, () -> store.append(USER, "goal_created",
                "{\"pad\":\"" + "x".repeat(AgentEventStore.MAX_PAYLOAD_CHARS) + "\"}",
                "goal:2:created", 2L, null, null));
        assertThrows(IllegalArgumentException.class, () -> store.append(0, "goal_created",
                "{}", "goal:3:created", 3L, null, null));
        assertThrows(IllegalArgumentException.class, () -> store.append(USER, "goal_created",
                "{}", "goal:3:created", 0L, null, null));
        assertThrows(IllegalArgumentException.class, () -> store.append(USER, "goal_created",
                "{}", "goal:3:created", null, -1L, null));

        assertEquals(0L, jdbc.queryForObject("SELECT COUNT(*) FROM agent_events", Long.class));
    }

    @Test
    @DisplayName("同事务：业务回滚时事件一并回滚（fail-closed）")
    void rollsBackWithBusinessTransaction() {
        assertThrows(IllegalStateException.class, () -> tx.execute(status -> {
            store.append(USER, "goal_created", "{\"goal_id\":9}", "goal:9:created",
                    9L, null, null);
            throw new IllegalStateException("业务失败");
        }));

        assertEquals(0L, jdbc.queryForObject("SELECT COUNT(*) FROM agent_events", Long.class));
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id = 0", Long.class));
    }

    private static long count(long userId) {
        Long value = jdbc.queryForObject("SELECT COUNT(*) FROM agent_events WHERE user_id = ?",
                Long.class, userId);
        return value == null ? 0L : value;
    }
}