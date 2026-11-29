package com.verbot.autonomy.outbox.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.outbox.dto.AutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.AutonomyOutboxListData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxItem;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxListData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkFailedRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkSentRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageData;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.entity.AgentOutbox;
import com.verbot.autonomy.outbox.mapper.AgentOutboxMapper;
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Autonomy 投递箱 RealDb 测试（K-J2 · AA-10）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖 Gate：入队去重（deduplicated=true）/ 到期与过期过滤 / mark-sent 幂等与 dead 冲突 /
 * mark-failed attempts + 指数退避 + 死信 / 用户历史过滤与分页 / 跨用户隔离 / 事件同事务。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例前清空
 * 测试用户的 {@code agent_outbox} 与 {@code agent_events}（outbox_*）以及历史残留的
 * 哨兵 {@code task_id=0} outbox_* 行，不触碰基线用户/其它业务行。K-EVENT 后 outbox_* 只落
 * {@code agent_events}（按 user_id 隔离）。</p>
 */
class AutonomyOutboxRealDbTest {

    private static final long USER = RealDbTestSupport.BASELINE_USER_ID;

    private static final long OTHER_USER = RealDbTestSupport.OTHER_USER_ID;

    private static JdbcTemplate jdbc;

    private static AgentOutboxMapper mapper;

    private static AutonomyOutboxService service;

    private static AutonomyProperties properties;

    private static TransactionTemplate tx;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, AgentOutbox.class);

        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(AgentOutboxMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(AgentOutboxMapper.class);
            jdbc = jdbcTemplate;

            properties = new AutonomyProperties();
            properties.setEnabled(true);
            service = new AutonomyOutboxService(mapper, new AgentEventStore(jdbcTemplate),
                    properties, new ObjectMapper());
            tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanup() {
        if (!dbAvailable) {
            return;
        }
        jdbc.update("DELETE FROM agent_outbox WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)"
                + " AND event_type LIKE 'outbox_%'", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'outbox_%'");
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        jdbc.update("DELETE FROM agent_outbox WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)"
                + " AND event_type LIKE 'outbox_%'", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'outbox_%'");
        properties.setEnabled(true);
        properties.getOutbox().setMaxAttempts(3);
    }

    // ==================================================================
    // 入队 / 去重
    // ==================================================================

    @Test
    @DisplayName("入队：首写 outbox_queued；同 dedupe 重复返回已有行 + deduplicated，不覆盖首写、不重复发事件")
    void createIsIdempotent() {
        InternalAutonomyOutboxMessageRequest request = messageRequest(USER, "daymind", 'a');
        request.setPriority("high");
        request.setTitle("早报");
        request.setBody("今日重点");
        request.setRelatedTaskId(123L);
        request.setExpiresAt(LocalDateTime.now().plusDays(1));

        InternalAutonomyOutboxMessageData first = inTx(() -> service.createMessage(request));
        assertFalse(first.deduplicated());
        InternalAutonomyOutboxItem created = first.message();
        assertNotNull(created.id());
        assertEquals(USER, created.userId());
        assertEquals("daymind", created.channel());
        assertEquals("high", created.priority());
        assertEquals("pending", created.status());
        assertEquals(0, created.attempts());
        assertNotNull(created.nextAttemptAt());
        assertEquals("今日重点", created.body());
        assertEquals(64, created.dedupeKey().length());
        assertEquals(1, countEvents("outbox_queued", created.id()));
        assertEquals(1, countRows(USER));

        // 首写字段不覆盖：重复请求带不同 title/body/priority 仍返回首写内容
        request.setTitle("改标题");
        request.setBody("改正文");
        request.setPriority("low");
        InternalAutonomyOutboxMessageData second = inTx(() -> service.createMessage(request));
        assertTrue(second.deduplicated());
        assertEquals(created.id(), second.message().id());
        assertEquals("早报", second.message().title());
        assertEquals("今日重点", second.message().body());
        assertEquals("high", second.message().priority());
        assertEquals(1, countRows(USER), "同 dedupe_key 只落一行");
        assertEquals(1, countEvents("outbox_queued", created.id()));

        // 不同 dedupe_key 是新消息
        InternalAutonomyOutboxMessageData other = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'b')));
        assertFalse(other.deduplicated());
        assertNotEquals(created.id(), other.message().id());
        assertEquals(2, countRows(USER));

        // 开关关闭：内部通道 503 AUTONOMY_DISABLED
        properties.setEnabled(false);
        AutonomyOutboxException disabled = assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(messageRequest(USER, "ws", 'c'))));
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, disabled.getStatus());
        assertEquals("AUTONOMY_DISABLED", disabled.getReasonCode());
    }

    @Test
    @DisplayName("入队参数：user_id/channel/priority/title/dedupe_key/related_task_id 非法 400")
    void createValidatesInput() {
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(messageRequest(0, "ws", 'a'))))
                .getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(messageRequest(USER, "sms", 'a'))))
                .getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(
                        messageRequest(USER, "ws", 'a', "URGENT")))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(
                        messageRequest(USER, "ws", 'a', "normal", "  ")))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(
                        messageRequest(USER, "ws", 'a', "normal", "t".repeat(256))))).getStatus());

        InternalAutonomyOutboxMessageRequest shortKey = messageRequest(USER, "ws", 'a');
        shortKey.setDedupeKey("abc");
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(shortKey))).getStatus());

        InternalAutonomyOutboxMessageRequest upperKey = messageRequest(USER, "ws", 'a');
        upperKey.setDedupeKey("A".repeat(64));
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(upperKey))).getStatus());

        InternalAutonomyOutboxMessageRequest badTask = messageRequest(USER, "ws", 'a');
        badTask.setRelatedTaskId(0L);
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.createMessage(badTask))).getStatus());
    }

    // ==================================================================
    // 到期 / 过期
    // ==================================================================

    @Test
    @DisplayName("到期查询：默认仅 pending 且 next_attempt_at<=now、未过期；排序与 limit；过期不投递")
    void internalListFiltersDueAndExpired() {
        LocalDateTime now = LocalDateTime.now();
        long later = inTx(() -> {
            InternalAutonomyOutboxMessageRequest request = messageRequest(USER, "ws", 'a');
            request.setNextAttemptAt(now.minusMinutes(1));
            return service.createMessage(request);
        }).message().id();
        long earlier = inTx(() -> {
            InternalAutonomyOutboxMessageRequest request = messageRequest(USER, "ws", 'b');
            request.setNextAttemptAt(now.minusMinutes(10));
            return service.createMessage(request);
        }).message().id();
        InternalAutonomyOutboxMessageRequest future = messageRequest(USER, "ws", 'c');
        future.setNextAttemptAt(now.plusHours(1));
        inTx(() -> service.createMessage(future));
        InternalAutonomyOutboxMessageRequest expired = messageRequest(USER, "ws", 'd');
        expired.setNextAttemptAt(now.minusMinutes(5));
        expired.setExpiresAt(now.minusMinutes(1));
        inTx(() -> service.createMessage(expired));
        long sent = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'e'))).message().id();
        inTx(() -> service.markSent(String.valueOf(sent), new InternalAutonomyOutboxMarkSentRequest()));

        InternalAutonomyOutboxListData due = service.listInternal(null, null);
        List<Long> ids = due.messages().stream().map(InternalAutonomyOutboxItem::id).toList();
        assertEquals(List.of(earlier, later), ids, "next_attempt_at ASC, id ASC；未来/过期不返回");
        assertEquals(1, service.listInternal(null, "1").messages().size(), "limit 生效");
        assertEquals(0, service.listInternal("failed", null).messages().size());
        assertEquals(1, service.listInternal("sent", null).messages().size());
        assertEquals(2, service.listInternal("pending", "50").messages().size());

        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.listInternal("bogus", null)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.listInternal(null, "0")).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.listInternal(null, "101")).getStatus());

        properties.setEnabled(false);
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, assertThrows(AutonomyOutboxException.class,
                () -> service.listInternal(null, null)).getStatus());
    }

    // ==================================================================
    // mark-sent
    // ==================================================================

    @Test
    @DisplayName("mark-sent：写 sent_at、清 next_attempt_at、outbox_sent 一次；重复幂等；dead 409；404/400")
    void markSentIdempotent() {
        long id = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'a'))).message().id();
        LocalDateTime sentAt = LocalDateTime.of(2026, 11, 29, 10, 30);
        InternalAutonomyOutboxMarkSentRequest request = new InternalAutonomyOutboxMarkSentRequest();
        request.setSentAt(sentAt);

        InternalAutonomyOutboxItem sent = inTx(() -> service.markSent(String.valueOf(id), request));
        assertEquals("sent", sent.status());
        assertEquals(sentAt, sent.sentAt());
        assertNull(sent.nextAttemptAt());
        assertEquals(1, countEvents("outbox_sent", id));
        assertEquals("sent", jdbc.queryForObject(
                "SELECT status FROM agent_outbox WHERE id = ?", String.class, id));

        InternalAutonomyOutboxItem again = inTx(() -> service.markSent(String.valueOf(id), request));
        assertEquals("sent", again.status());
        assertEquals(1, countEvents("outbox_sent", id), "重复回写不重复发事件");

        // dead 不可回写为 sent
        long deadId = deadMessage(USER, 'b');
        AutonomyOutboxException conflict = assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markSent(String.valueOf(deadId),
                        new InternalAutonomyOutboxMarkSentRequest())));
        assertEquals(HttpStatus.CONFLICT, conflict.getStatus());
        assertEquals("AUTONOMY_OUTBOX_STATE_CONFLICT", conflict.getReasonCode());

        assertEquals(HttpStatus.NOT_FOUND, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markSent("99999999",
                        new InternalAutonomyOutboxMarkSentRequest()))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markSent("abc",
                        new InternalAutonomyOutboxMarkSentRequest()))).getStatus());

        properties.setEnabled(false);
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markSent(String.valueOf(id),
                        new InternalAutonomyOutboxMarkSentRequest()))).getStatus());
    }

    // ==================================================================
    // mark-failed / 退避 / 死信
    // ==================================================================

    @Test
    @DisplayName("退避可配：retry-base-seconds/retry-max-seconds 生效（不再写死 30s/1h）")
    void backoffUsesConfiguredBaseAndCap() {
        AutonomyProperties custom = new AutonomyProperties();
        custom.setEnabled(true);
        custom.getOutbox().setMaxAttempts(5);
        custom.getOutbox().setRetryBaseSeconds(120);
        custom.getOutbox().setRetryMaxSeconds(180);
        AutonomyOutboxService customService = new AutonomyOutboxService(mapper,
                new AgentEventStore(jdbc), custom, new ObjectMapper());

        long id = inTx(() -> customService.createMessage(
                messageRequest(USER, "ws", 'e'))).message().id();
        LocalDateTime before = LocalDateTime.now();
        InternalAutonomyOutboxItem first = inTx(() -> customService.markFailed(
                String.valueOf(id), failedRequest("超时", null, null)));
        assertEquals("failed", first.status());
        assertTrue(first.nextAttemptAt().isAfter(before.plusSeconds(110)),
                "第 1 次退避应取配置基数 120s");
        assertTrue(first.nextAttemptAt().isBefore(before.plusSeconds(150)),
                "第 1 次退避不应超过基数太多");

        InternalAutonomyOutboxItem second = inTx(() -> customService.markFailed(
                String.valueOf(id), failedRequest("超时", null, null)));
        assertEquals(2, second.attempts());
        // 指数退避 240s 应被 retry-max-seconds=180 截断
        assertTrue(second.nextAttemptAt().isBefore(before.plusSeconds(200)),
                "第 2 次退避应被配置上限 180s 截断");
        assertTrue(second.nextAttemptAt().isAfter(before.plusSeconds(160)),
                "第 2 次退避仍应接近上限 180s");
    }

    @Test
    @DisplayName("mark-failed：attempts+1、指数退避、outbox_failed；达上限→dead+outbox_dead；retryable=false 直接死信")
    void markFailedRetriesAndDeadLetter() {
        long id = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'a'))).message().id();

        LocalDateTime beforeFirst = LocalDateTime.now();
        InternalAutonomyOutboxItem failed1 = inTx(() -> service.markFailed(String.valueOf(id),
                failedRequest("连接超时", null, null)));
        assertEquals("failed", failed1.status());
        assertEquals(1, failed1.attempts());
        assertEquals("连接超时", failed1.lastError());
        assertNotNull(failed1.nextAttemptAt());
        assertTrue(failed1.nextAttemptAt().isAfter(beforeFirst.plusSeconds(20)),
                "首次退避约 30s");
        assertEquals(1, countEvents("outbox_failed", id));
        assertEquals(1, payloadInt("outbox_failed", id, "attempts"));
        assertEquals("delivery_failed",
                payloadString("outbox_failed", id, "error_code"));

        InternalAutonomyOutboxItem failed2 = inTx(() -> service.markFailed(String.valueOf(id),
                failedRequest("连接超时", null, null)));
        assertEquals("failed", failed2.status());
        assertEquals(2, failed2.attempts());
        assertEquals(2, countEvents("outbox_failed", id));
        assertEquals(1, countEventsWithAttempts("outbox_failed", id, 2));

        InternalAutonomyOutboxItem dead = inTx(() -> service.markFailed(String.valueOf(id),
                failedRequest("连接超时", null, null)));
        assertEquals("dead", dead.status());
        assertEquals(3, dead.attempts());
        assertNull(dead.nextAttemptAt());
        assertEquals(1, countEvents("outbox_dead", id));
        assertEquals(3, payloadInt("outbox_dead", id, "attempts"));

        // 终态冲突：dead 再失败 / dead 成功 均 409
        AutonomyOutboxException deadConflict = assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed(String.valueOf(id),
                        failedRequest("再次失败", null, null))));
        assertEquals("AUTONOMY_OUTBOX_STATE_CONFLICT", deadConflict.getReasonCode());
        assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markSent(String.valueOf(id),
                        new InternalAutonomyOutboxMarkSentRequest())));

        // retryable=false：一次即死信
        long nonRetryable = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'b'))).message().id();
        InternalAutonomyOutboxItem deadDirect = inTx(() -> service.markFailed(
                String.valueOf(nonRetryable), failedRequest("不可重试", false, null)));
        assertEquals("dead", deadDirect.status());
        assertEquals(1, deadDirect.attempts());
        assertEquals(1, countEvents("outbox_dead", nonRetryable));

        // retry_after_seconds 提示优先
        long hinted = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'c'))).message().id();
        LocalDateTime beforeHint = LocalDateTime.now();
        InternalAutonomyOutboxItem hintedFailed = inTx(() -> service.markFailed(
                String.valueOf(hinted), failedRequest("稍后重试", null, 120)));
        assertEquals("failed", hintedFailed.status());
        assertTrue(hintedFailed.nextAttemptAt().isAfter(beforeHint.plusSeconds(100)));

        // 已 sent 不可回写失败
        long sentId = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'd'))).message().id();
        inTx(() -> service.markSent(String.valueOf(sentId),
                new InternalAutonomyOutboxMarkSentRequest()));
        AutonomyOutboxException sentConflict = assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed(String.valueOf(sentId),
                        failedRequest("失败", null, null))));
        assertEquals("AUTONOMY_OUTBOX_STATE_CONFLICT", sentConflict.getReasonCode());
    }

    @Test
    @DisplayName("mark-failed：正文不入 last_error（脱敏为 [body]）；error_message/retry_after 非法 400；404")
    void markFailedRedactsBodyAndValidates() {
        InternalAutonomyOutboxMessageRequest request = messageRequest(USER, "ws", 'a');
        request.setBody("机密正文");
        long id = inTx(() -> service.createMessage(request)).message().id();

        InternalAutonomyOutboxItem failed = inTx(() -> service.markFailed(String.valueOf(id),
                failedRequest("发送失败：机密正文", null, null)));
        assertTrue(failed.lastError().contains("[body]"));
        assertFalse(failed.lastError().contains("机密正文"));

        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed(String.valueOf(id),
                        failedRequest("   ", null, null)))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed(String.valueOf(id),
                        failedRequest("e".repeat(513), null, null)))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed(String.valueOf(id),
                        failedRequest("e", null, -1)))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed(String.valueOf(id),
                        failedRequest("e", null, 86401)))).getStatus());
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(AutonomyOutboxException.class,
                () -> inTx(() -> service.markFailed("99999999",
                        failedRequest("e", null, null)))).getStatus());
    }

    // ==================================================================
    // 用户历史 / 跨用户
    // ==================================================================

    @Test
    @DisplayName("用户历史：created_at DESC,id DESC 分页、status 过滤、跨用户不可见、参数 400")
    void userListFiltersAndPagination() {
        long first = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'a'))).message().id();
        long second = inTx(() -> service.createMessage(
                messageRequest(USER, "daymind", 'b'))).message().id();
        long third = inTx(() -> service.createMessage(
                messageRequest(USER, "inbox", 'c'))).message().id();
        inTx(() -> service.markSent(String.valueOf(second),
                new InternalAutonomyOutboxMarkSentRequest()));
        long otherId = inTx(() -> service.createMessage(
                messageRequest(OTHER_USER, "ws", 'd'))).message().id();

        AutonomyOutboxListData all = service.list(USER, null, null, null);
        assertEquals(3, all.items().size());
        assertFalse(all.items().stream().anyMatch(i -> i.id() == otherId));
        assertEquals(List.of(third, second, first),
                all.items().stream().map(AutonomyOutboxItem::id).toList(),
                "created_at DESC, id DESC");

        AutonomyOutboxListData page1 = service.list(USER, null, "2", null);
        assertEquals(2, page1.items().size());
        assertNotNull(page1.nextCursor());
        AutonomyOutboxListData page2 = service.list(USER, null, "2", page1.nextCursor());
        assertEquals(1, page2.items().size());
        assertNull(page2.nextCursor());

        assertEquals(1, service.list(USER, "sent", null, null).items().size());
        assertEquals(2, service.list(USER, "pending", null, null).items().size());

        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.list(USER, "bogus", null, null)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.list(USER, null, "0", null)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.list(USER, null, null, "abc")).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyOutboxException.class,
                () -> service.list(USER, null, null, String.valueOf(otherId))).getStatus(),
                "cursor 必须属于当前用户");
    }

    // ==================================================================
    // 事件
    // ==================================================================

    @Test
    @DisplayName("事件落库：outbox_* 只在 agent_events 且按 user_id 隔离；task_events 无 task_id=0 新行")
    void outboxEventsStayInAgentEvents() {
        long id = inTx(() -> service.createMessage(
                messageRequest(USER, "ws", 'a'))).message().id();
        inTx(() -> service.markSent(String.valueOf(id),
                new InternalAutonomyOutboxMarkSentRequest()));
        long deadId = deadMessage(USER, 'b');
        long otherId = inTx(() -> service.createMessage(
                messageRequest(OTHER_USER, "ws", 'c'))).message().id();

        List<String> types = jdbc.queryForList(
                "SELECT DISTINCT event_type FROM agent_events WHERE user_id = ? AND outbox_id = ?"
                        + " ORDER BY event_type",
                String.class, USER, id);
        assertEquals(List.of("outbox_queued", "outbox_sent"), types);
        assertEquals(List.of("outbox_dead", "outbox_queued"), jdbc.queryForList(
                "SELECT DISTINCT event_type FROM agent_events WHERE user_id = ? AND outbox_id = ?"
                        + " ORDER BY event_type",
                String.class, USER, deadId));

        Map<String, Object> row = jdbc.queryForMap(
                "SELECT user_id, goal_id, semantic_key, created_at FROM agent_events"
                        + " WHERE event_type = 'outbox_sent' AND outbox_id = ?",
                id);
        assertEquals(USER, ((Number) row.get("user_id")).longValue(),
                "事件必须按 user_id 隔离");
        assertNull(row.get("goal_id"), "outbox 事件不关联目标");
        assertEquals("outbox:" + id + ":sent", row.get("semantic_key"));
        assertNotNull(row.get("created_at"));

        // user_id 隔离：他人消息的事件归他人
        assertEquals(OTHER_USER, jdbc.queryForObject(
                "SELECT user_id FROM agent_events WHERE event_type = 'outbox_queued'"
                        + " AND outbox_id = ?", Long.class, otherId).longValue());
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE outbox_id = ? AND user_id <> ?",
                Long.class, id, USER));

        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id = 0", Long.class));
    }

    // ==================================================================
    // 辅助
    // ==================================================================

    private static <T> T inTx(Supplier<T> action) {
        return tx.execute(status -> action.get());
    }

    private static long deadMessage(long userId, char keyChar) {
        long id = inTx(() -> service.createMessage(
                messageRequest(userId, "ws", keyChar))).message().id();
        inTx(() -> service.markFailed(String.valueOf(id),
                failedRequest("不可重试", false, null)));
        return id;
    }

    private static InternalAutonomyOutboxMessageRequest messageRequest(long userId, String channel,
                                                                       char keyChar) {
        return messageRequest(userId, channel, keyChar, null, null);
    }

    private static InternalAutonomyOutboxMessageRequest messageRequest(long userId, String channel,
                                                                       char keyChar,
                                                                       String priority) {
        return messageRequest(userId, channel, keyChar, priority, null);
    }

    private static InternalAutonomyOutboxMessageRequest messageRequest(long userId, String channel,
                                                                       char keyChar,
                                                                       String priority,
                                                                       String title) {
        InternalAutonomyOutboxMessageRequest request = new InternalAutonomyOutboxMessageRequest();
        request.setUserId(userId);
        request.setChannel(channel);
        request.setPriority(priority);
        request.setTitle(title == null ? "测试消息" : title);
        request.setDedupeKey(String.valueOf(keyChar).repeat(64));
        return request;
    }

    private static InternalAutonomyOutboxMarkFailedRequest failedRequest(String errorMessage,
                                                                         Boolean retryable,
                                                                         Integer retryAfter) {
        InternalAutonomyOutboxMarkFailedRequest request =
                new InternalAutonomyOutboxMarkFailedRequest();
        request.setErrorMessage(errorMessage);
        request.setRetryable(retryable);
        request.setRetryAfterSeconds(retryAfter);
        return request;
    }

    private static long countRows(long userId) {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", Long.class, userId);
        return count == null ? 0L : count;
    }

    private static long countEvents(String eventType, long outboxId) {
        return countEventsWithAttempts(eventType, outboxId, null);
    }

    private static long countEventsWithAttempts(String eventType, long outboxId,
                                                Integer attempts) {
        String sql = "SELECT COUNT(*) FROM agent_events WHERE event_type = ? AND outbox_id = ?";
        Long count = attempts == null
                ? jdbc.queryForObject(sql, Long.class, eventType, outboxId)
                : jdbc.queryForObject(sql + " AND JSON_UNQUOTE(JSON_EXTRACT(payload_json,"
                                + " '$.attempts')) = ?",
                        Long.class, eventType, outboxId, String.valueOf(attempts));
        return count == null ? 0L : count;
    }

    private static int payloadInt(String eventType, long outboxId, String field) {
        String value = jdbc.queryForObject(
                "SELECT JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$." + field + "')) FROM agent_events"
                        + " WHERE event_type = ? AND outbox_id = ?",
                String.class, eventType, outboxId);
        return value == null ? -1 : Integer.parseInt(value);
    }

    private static String payloadString(String eventType, long outboxId, String field) {
        return jdbc.queryForObject(
                "SELECT JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$." + field + "')) FROM agent_events"
                        + " WHERE event_type = ? AND outbox_id = ?",
                String.class, eventType, outboxId);
    }
}