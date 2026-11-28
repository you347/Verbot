package com.verbot.autonomy.inbox.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.AutonomyInboxDecisionRequest;
import com.verbot.autonomy.inbox.dto.AutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.AutonomyInboxListData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxAckRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxClaimRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxListData;
import com.verbot.autonomy.inbox.entity.AgentInbox;
import com.verbot.autonomy.inbox.mapper.AgentInboxMapper;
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
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Autonomy 收件箱 RealDb 测试（K-J2）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖 Gate：写入去重（deduplicated=true + inbox_deduplicated）/ pending 到期查询 /
 * claim 单赢家与 60s 租约过期重领 / ack 终态幂等与租约丢失 / 决策幂等（approve/reject/defer）/
 * 同 goal pending 提案唯一 / 跨用户 404 / 事件同事务。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例前清空
 * 测试用户的 {@code agent_inbox} 与 {@code agent_events}（inbox_*）以及历史残留的
 * 哨兵 {@code task_id=0} inbox_* 行，不触碰基线用户/其它业务行。K-EVENT 后 inbox_* 只落
 * {@code agent_events}（按 user_id 隔离）。</p>
 */
class AutonomyInboxRealDbTest {

    private static final long USER = RealDbTestSupport.BASELINE_USER_ID;

    private static final long OTHER_USER = RealDbTestSupport.OTHER_USER_ID;

    private static JdbcTemplate jdbc;

    private static AgentInboxMapper mapper;

    private static AutonomyInboxService service;

    private static AutonomyProperties properties;

    private static TransactionTemplate tx;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, AgentInbox.class);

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
            configuration.addMapper(AgentInboxMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(AgentInboxMapper.class);
            jdbc = jdbcTemplate;

            properties = new AutonomyProperties();
            properties.setEnabled(true);
            service = new AutonomyInboxService(mapper, new AgentEventStore(jdbcTemplate),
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
        jdbc.update("DELETE FROM agent_inbox WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)"
                + " AND event_type LIKE 'inbox_%'", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'inbox_%'");
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        jdbc.update("DELETE FROM agent_inbox WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)"
                + " AND event_type LIKE 'inbox_%'", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'inbox_%'");
        properties.setEnabled(true);
        properties.getInbox().setLeaseSeconds(60);
        properties.getInbox().setClaimLimit(20);
    }

    // ==================================================================
    // 写入去重
    // ==================================================================

    @Test
    @DisplayName("写入：首写 inbox_received；同 dedupe 重复返回已有行 + deduplicated，不新建不覆盖")
    void createIsIdempotent() {
        InternalAutonomyInboxEventRequest request = eventRequest(USER, "task_completed",
                "scheduler", "task-1");
        request.setPayloadJson(Map.of("task_id", 123, "status", "succeeded"));

        InternalAutonomyInboxEventData first = inTx(() -> service.createEvent(request));
        assertFalse(first.deduplicated());
        InternalAutonomyInboxItem created = first.event();
        assertNotNull(created.id());
        assertEquals(USER, created.userId());
        assertEquals("pending", created.status());
        assertEquals(0, created.attempts());
        assertNotNull(created.availableAt());
        assertEquals(64, created.dedupeKey().length());
        assertEquals(AutonomyInboxService.dedupeKey("task_completed", "scheduler", "task-1", USER),
                created.dedupeKey());
        assertEquals(1, countEvents("inbox_received", created.id()));
        assertEquals(1, countRows(USER));

        // 首写字段不覆盖：重复请求带不同 payload 仍返回首写内容
        request.setPayloadJson(Map.of("task_id", 999));
        InternalAutonomyInboxEventData second = inTx(() -> service.createEvent(request));
        assertTrue(second.deduplicated());
        assertEquals(created.id(), second.event().id());
        assertEquals(123, second.event().payloadJson().get("task_id"));
        assertEquals(1, countRows(USER), "同 dedupe_key 只落一行");
        assertEquals(1, countEvents("inbox_received", created.id()));
        assertEquals(1, countEvents("inbox_deduplicated", created.id()));

        // 第三次重复：事件语义键幂等，不重复落 inbox_deduplicated
        InternalAutonomyInboxEventData third = inTx(() -> service.createEvent(request));
        assertTrue(third.deduplicated());
        assertEquals(1, countEvents("inbox_deduplicated", created.id()));

        // 不同 source_id 是新事件
        InternalAutonomyInboxEventData other = inTx(() -> service.createEvent(
                eventRequest(USER, "task_completed", "scheduler", "task-2")));
        assertFalse(other.deduplicated());
        assertNotEquals(created.id(), other.event().id());
        assertEquals(2, countRows(USER));

        // 开关关闭：内部通道 503 AUTONOMY_DISABLED
        properties.setEnabled(false);
        AutonomyInboxException disabled = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.createEvent(
                        eventRequest(USER, "task_completed", "scheduler", "task-3"))));
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, disabled.getStatus());
        assertEquals("AUTONOMY_DISABLED", disabled.getReasonCode());
    }

    @Test
    @DisplayName("写入参数：user_id/event_type/source/source_id 非法 400；source_id 允许空串")
    void createValidatesInput() {
        InternalAutonomyInboxEventRequest blankSource = eventRequest(USER, "task_completed",
                "scheduler", "");
        InternalAutonomyInboxEventData stored = inTx(() -> service.createEvent(blankSource));
        assertEquals("", stored.event().sourceId());
        assertEquals(AutonomyInboxService.dedupeKey("task_completed", "scheduler", "", USER),
                stored.event().dedupeKey());

        InternalAutonomyInboxEventRequest noUser = eventRequest(USER, "task_completed",
                "scheduler", "x");
        noUser.setUserId(null);
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.createEvent(noUser))).getStatus());

        InternalAutonomyInboxEventRequest blankType = eventRequest(USER, "  ", "scheduler", "x");
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.createEvent(blankType))).getStatus());

        InternalAutonomyInboxEventRequest longType = eventRequest(USER,
                "a".repeat(65), "scheduler", "x");
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.createEvent(longType))).getStatus());

        InternalAutonomyInboxEventRequest longSourceId = eventRequest(USER, "task_completed",
                "scheduler", "s".repeat(129));
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.createEvent(longSourceId))).getStatus());
    }

    // ==================================================================
    // 到期查询
    // ==================================================================

    @Test
    @DisplayName("到期查询：默认仅 pending 且 available_at<=now；available_at ASC,id ASC；limit 受 claim-limit 钳制")
    void internalListFiltersDueEvents() {
        long due = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "m-1"))).event().id();
        long future = inTx(() -> {
            InternalAutonomyInboxEventRequest request =
                    eventRequest(USER, "memory_due", "scheduler", "m-2");
            request.setAvailableAt(LocalDateTime.now().plusHours(1));
            return service.createEvent(request);
        }).event().id();

        InternalAutonomyInboxListData dueList = service.listInternal(null, null, "50");
        List<Long> ids = dueList.events().stream().map(InternalAutonomyInboxItem::id).toList();
        assertTrue(ids.contains(due));
        assertFalse(ids.contains(future), "未到 available_at 的行不返回");
        assertNull(dueList.nextCursor());

        InternalAutonomyInboxListData all = service.listInternal(null,
                LocalDateTime.now().plusHours(2).toString(), "50");
        assertTrue(all.events().stream().anyMatch(e -> e.id() == future));

        // claim-limit 钳制（配置 2，请求 50 → 2）
        properties.getInbox().setClaimLimit(2);
        inTx(() -> service.createEvent(eventRequest(USER, "memory_due", "scheduler", "m-3")));
        inTx(() -> service.createEvent(eventRequest(USER, "memory_due", "scheduler", "m-4")));
        assertEquals(2, service.listInternal(null, null, "50").events().size());

        // 非法 status / available_before / limit 400
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> service.listInternal("bogus", null, null)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> service.listInternal(null, "not-a-date", null)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> service.listInternal(null, null, "0")).getStatus());
    }

    // ==================================================================
    // claim / 租约
    // ==================================================================

    @Test
    @DisplayName("claim：单赢家、attempts+1、租约占用 409；租约过期可重领；终态不可领取")
    void claimSingleWinnerAndLease() throws Exception {
        long id = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "c-1"))).event().id();

        InternalAutonomyInboxItem claimed = inTx(() -> service.claim(String.valueOf(id),
                claimRequest("worker-a", 60)));
        assertEquals("processing", claimed.status());
        assertEquals("worker-a", claimed.claimedBy());
        assertEquals(1, claimed.attempts());
        assertNotNull(claimed.leaseUntil());
        assertTrue(claimed.leaseUntil().isAfter(LocalDateTime.now().plusSeconds(30)));

        AutonomyInboxException held = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim(String.valueOf(id), claimRequest("worker-b", 60))));
        assertEquals("AUTONOMY_INBOX_LEASE_HELD", held.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, held.getStatus());

        // 并发 claim：只有 1 个赢家
        long concurrentId = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "c-2"))).event().id();
        List<String> results = concurrentClaim(concurrentId);
        assertEquals(1, results.stream().filter(r -> r.startsWith("ok:")).count(), results.toString());
        assertEquals(1, results.stream()
                .filter(r -> r.equals("err:AUTONOMY_INBOX_LEASE_HELD")).count(), results.toString());
        assertEquals(1, mapper.selectById(concurrentId).getAttempts());

        // 租约过期后可被重新领取（attempts 累加）
        jdbc.update("UPDATE agent_inbox SET lease_until = ? WHERE id = ?",
                LocalDateTime.now().minusSeconds(5), id);
        InternalAutonomyInboxItem reclaimed = inTx(() -> service.claim(String.valueOf(id),
                claimRequest("worker-b", 60)));
        assertEquals("worker-b", reclaimed.claimedBy());
        assertEquals(2, reclaimed.attempts());

        // 未到期不可领取
        long futureId = inTx(() -> {
            InternalAutonomyInboxEventRequest request =
                    eventRequest(USER, "memory_due", "scheduler", "c-3");
            request.setAvailableAt(LocalDateTime.now().plusMinutes(10));
            return service.createEvent(request);
        }).event().id();
        AutonomyInboxException notDue = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim(String.valueOf(futureId),
                        claimRequest("worker-a", 60))));
        assertEquals("AUTONOMY_INBOX_NOT_CLAIMABLE", notDue.getReasonCode());

        // 不存在 / 非法 id / 非法租约
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim("99999999", claimRequest("worker-a", 60))))
                .getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim("abc", claimRequest("worker-a", 60)))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim(String.valueOf(futureId),
                        claimRequest("worker-a", 601)))).getStatus());
        properties.setEnabled(false);
        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim(String.valueOf(id), claimRequest("x", 60))))
                .getStatus());
        properties.setEnabled(true);

        // 终态不可领取
        inTx(() -> service.ack(String.valueOf(id), ackRequest("worker-b", "done", null)));
        AutonomyInboxException terminal = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.claim(String.valueOf(id), claimRequest("worker-c", 60))));
        assertEquals("AUTONOMY_INBOX_NOT_CLAIMABLE", terminal.getReasonCode());
    }

    // ==================================================================
    // ack
    // ==================================================================

    @Test
    @DisplayName("ack：终态幂等、不同 outcome 409、非持有者/过期 409 LEASE_LOST、dropped 发 inbox_dropped")
    void ackIdempotentAndLeaseLost() {
        long id = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "a-1"))).event().id();

        // 未领取直接 ack → LEASE_LOST
        AutonomyInboxException unclaimed = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.ack(String.valueOf(id),
                        ackRequest("worker-a", "done", null))));
        assertEquals("AUTONOMY_INBOX_LEASE_LOST", unclaimed.getReasonCode());

        inTx(() -> service.claim(String.valueOf(id), claimRequest("worker-a", 60)));
        AutonomyInboxException wrongHolder = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.ack(String.valueOf(id),
                        ackRequest("worker-b", "done", null))));
        assertEquals("AUTONOMY_INBOX_LEASE_LOST", wrongHolder.getReasonCode());

        InternalAutonomyInboxItem done = inTx(() -> service.ack(String.valueOf(id),
                ackRequest("worker-a", "done", null)));
        assertEquals("done", done.status());
        assertNull(done.claimedBy());
        assertNull(done.leaseUntil());
        assertNotNull(done.processedAt());

        InternalAutonomyInboxItem doneAgain = inTx(() -> service.ack(String.valueOf(id),
                ackRequest("worker-a", "done", null)));
        assertEquals("done", doneAgain.status());
        assertEquals(0, countEvents("inbox_dropped", id));

        AutonomyInboxException conflict = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.ack(String.valueOf(id),
                        ackRequest("worker-a", "dropped", null))));
        assertEquals("AUTONOMY_INBOX_ACK_CONFLICT", conflict.getReasonCode());

        // dropped：终态 + inbox_dropped（reason_code=acked_dropped），重复幂等不重复发事件
        long droppedId = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "a-2"))).event().id();
        inTx(() -> service.claim(String.valueOf(droppedId), claimRequest("worker-a", 60)));
        InternalAutonomyInboxItem dropped = inTx(() -> service.ack(String.valueOf(droppedId),
                ackRequest("worker-a", "dropped", null)));
        assertEquals("dropped", dropped.status());
        assertEquals(1, countEvents("inbox_dropped", droppedId));
        assertEquals("acked_dropped", jdbc.queryForObject(
                "SELECT JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$.reason_code')) FROM agent_events"
                        + " WHERE event_type = 'inbox_dropped' AND inbox_id = ?",
                String.class, droppedId));
        inTx(() -> service.ack(String.valueOf(droppedId), ackRequest("worker-a", "dropped", null)));
        assertEquals(1, countEvents("inbox_dropped", droppedId));

        // failed：写 last_error，不发额外事件
        long failedId = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "a-3"))).event().id();
        inTx(() -> service.claim(String.valueOf(failedId), claimRequest("worker-a", 60)));
        InternalAutonomyInboxItem failed = inTx(() -> service.ack(String.valueOf(failedId),
                ackRequest("worker-a", "failed", "模型超时")));
        assertEquals("failed", failed.status());
        assertEquals("模型超时", failed.lastError());
        assertEquals(0, countEvents("inbox_dropped", failedId));

        // 租约过期后旧持有者 ack → LEASE_LOST
        long expiredId = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "a-4"))).event().id();
        inTx(() -> service.claim(String.valueOf(expiredId), claimRequest("worker-a", 60)));
        jdbc.update("UPDATE agent_inbox SET lease_until = ? WHERE id = ?",
                LocalDateTime.now().minusSeconds(5), expiredId);
        AutonomyInboxException expired = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.ack(String.valueOf(expiredId),
                        ackRequest("worker-a", "done", null))));
        assertEquals("AUTONOMY_INBOX_LEASE_LOST", expired.getReasonCode());

        // outcome / id 非法
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.ack(String.valueOf(expiredId),
                        ackRequest("worker-a", "unknown", null)))).getStatus());
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.ack("99999999",
                        ackRequest("worker-a", "done", null)))).getStatus());
    }

    // ==================================================================
    // 提案唯一 / 决策
    // ==================================================================

    @Test
    @DisplayName("提案唯一：同 goal pending 最多 1（不同 source_id 409）；同 dedupe 重放 deduplicated")
    void proposalUniqueness() {
        InternalAutonomyInboxEventRequest first = eventRequest(USER, "proposal", "scheduler",
                "p-1");
        first.setGoalId(9001L);
        first.setPayloadJson(Map.of("goal_id", 9001, "plan_hash", "h1", "risk", "low",
                "summary", "继续推进"));
        long id = inTx(() -> service.createEvent(first)).event().id();

        InternalAutonomyInboxEventRequest second = eventRequest(USER, "proposal", "scheduler",
                "p-2");
        second.setGoalId(9001L);
        AutonomyInboxException pending = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.createEvent(second)));
        assertEquals("AUTONOMY_INBOX_PROPOSAL_PENDING", pending.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, pending.getStatus());
        assertEquals(1, countRows(USER), "冲突不得落新行");

        // 同一计划重放（同 dedupe_key）返回已有行，而不是冲突
        InternalAutonomyInboxEventData replay = inTx(() -> service.createEvent(first));
        assertTrue(replay.deduplicated());
        assertEquals(id, replay.event().id());

        // 不同 goal 的 pending 提案互不影响；goal_id 为空的提案不受唯一约束
        InternalAutonomyInboxEventRequest otherGoal = eventRequest(USER, "proposal", "scheduler",
                "p-3");
        otherGoal.setGoalId(9002L);
        inTx(() -> service.createEvent(otherGoal));
        InternalAutonomyInboxEventRequest noGoal = eventRequest(USER, "proposal", "scheduler",
                "p-4");
        inTx(() -> service.createEvent(noGoal));
        inTx(() -> service.createEvent(eventRequest(USER, "proposal", "scheduler", "p-5")));
        assertEquals(4, countRows(USER));

        // 决策后释放名额（approve → done，pending 计数归零）
        inTx(() -> service.decide(USER, String.valueOf(id), decision("approve", "同意")));
        InternalAutonomyInboxEventRequest afterDecision = eventRequest(USER, "proposal",
                "scheduler", "p-6");
        afterDecision.setGoalId(9001L);
        inTx(() -> service.createEvent(afterDecision));
        assertEquals(1, countPendingProposals(USER, 9001L));
    }

    @Test
    @DisplayName("决策：approve→done / reject→dropped / defer 保持 pending；重复幂等、不同决策 409、inbox_decided 同事务")
    void decisionIdempotentAndStateMachine() {
        long approveId = proposal(USER, 9101L, "d-1");
        AutonomyInboxItem approved = inTx(() -> service.decide(USER, String.valueOf(approveId),
                decision("approve", "同意执行")));
        assertEquals("done", approved.status());
        assertEquals("approve", approved.payloadJson().get("decision"));
        assertEquals("同意执行", approved.payloadJson().get("decision_reason"));
        assertNotNull(approved.processedAt());
        assertEquals(1, countEvents("inbox_decided", approveId));
        assertEquals("approve", jdbc.queryForObject(
                "SELECT JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$.decision')) FROM agent_events"
                        + " WHERE event_type = 'inbox_decided' AND inbox_id = ?",
                String.class, approveId));

        AutonomyInboxItem approveAgain = inTx(() -> service.decide(USER,
                String.valueOf(approveId), decision("approve", "重复")));
        assertEquals("done", approveAgain.status());
        assertEquals(1, countEvents("inbox_decided", approveId), "重复相同决策不重复发事件");
        assertEquals("同意执行", approveAgain.payloadJson().get("decision_reason"),
                "幂等重放不覆盖决策说明");

        AutonomyInboxException different = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, String.valueOf(approveId),
                        decision("reject", null))));
        assertEquals("AUTONOMY_INBOX_ALREADY_DECIDED", different.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, different.getStatus());

        long rejectId = proposal(USER, 9102L, "d-2");
        AutonomyInboxItem rejected = inTx(() -> service.decide(USER, String.valueOf(rejectId),
                decision("reject", null)));
        assertEquals("dropped", rejected.status());
        assertEquals(1, countEvents("inbox_decided", rejectId));
        assertEquals(0, countEvents("inbox_dropped", rejectId), "决策只发 inbox_decided");

        long deferId = proposal(USER, 9103L, "d-3");
        AutonomyInboxItem deferred = inTx(() -> service.decide(USER, String.valueOf(deferId),
                decision("defer", "稍后")));
        assertEquals("pending", deferred.status());
        assertNull(deferred.processedAt());
        assertTrue(deferred.payloadJson().get("decision").equals("defer"));
        LocalDateTime availableAt = jdbc.queryForObject(
                "SELECT available_at FROM agent_inbox WHERE id = ?", LocalDateTime.class, deferId);
        assertNotNull(availableAt);
        assertTrue(availableAt.isAfter(LocalDateTime.now().plusMinutes(30)),
                "defer 应推迟 available_at");
        assertEquals(1, countEvents("inbox_decided", deferId));
        inTx(() -> service.decide(USER, String.valueOf(deferId), decision("defer", null)));
        assertEquals(1, countEvents("inbox_decided", deferId));
        AutonomyInboxException afterDefer = assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, String.valueOf(deferId),
                        decision("approve", null))));
        assertEquals("AUTONOMY_INBOX_ALREADY_DECIDED", afterDefer.getReasonCode());

        // 非 proposal / processing / 非法 decision / 越权 / 不存在
        long plainId = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "d-4"))).event().id();
        assertEquals("AUTONOMY_INBOX_NOT_DECIDABLE", assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, String.valueOf(plainId),
                        decision("approve", null)))).getReasonCode());

        long processingId = proposal(USER, 9105L, "d-5");
        inTx(() -> service.claim(String.valueOf(processingId), claimRequest("worker-a", 60)));
        assertEquals("AUTONOMY_INBOX_NOT_DECIDABLE", assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, String.valueOf(processingId),
                        decision("approve", null)))).getReasonCode());

        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, String.valueOf(deferId),
                        decision("maybe", null)))).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, String.valueOf(deferId),
                        decision("approve", "r".repeat(513))))).getStatus());
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(OTHER_USER, String.valueOf(rejectId),
                        decision("approve", null)))).getStatus());
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(AutonomyInboxException.class,
                () -> inTx(() -> service.decide(USER, "99999999",
                        decision("approve", null)))).getStatus());
    }

    // ==================================================================
    // 用户列表 / 跨用户
    // ==================================================================

    @Test
    @DisplayName("用户列表：created_at DESC,id DESC 分页、status/event_type 过滤、跨用户不可见、参数 400")
    void userListFiltersAndPagination() {
        long first = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "l-1"))).event().id();
        long second = proposal(USER, 9201L, "l-2");
        long third = inTx(() -> service.createEvent(
                eventRequest(USER, "input_requested", "daymind", "l-3"))).event().id();
        long otherId = inTx(() -> service.createEvent(
                eventRequest(OTHER_USER, "memory_due", "scheduler", "l-4"))).event().id();

        AutonomyInboxListData all = service.list(USER, null, null, null, null);
        assertEquals(3, all.items().size());
        assertFalse(all.items().stream().anyMatch(i -> i.id() == otherId));
        List<Long> ordered = all.items().stream().map(AutonomyInboxItem::id).toList();
        assertEquals(List.of(third, second, first), ordered, "created_at DESC, id DESC");

        AutonomyInboxListData page1 = service.list(USER, null, null, "2", null);
        assertEquals(2, page1.items().size());
        assertNotNull(page1.nextCursor());
        AutonomyInboxListData page2 = service.list(USER, null, null, "2", page1.nextCursor());
        assertEquals(1, page2.items().size());
        assertNull(page2.nextCursor());

        assertEquals(1, service.list(USER, "pending", "proposal", null, null).items().size());
        assertEquals(0, service.list(USER, "done", null, null, null).items().size());

        assertThrows(AutonomyInboxException.class,
                () -> service.list(USER, "bogus", null, null, null));
        assertThrows(AutonomyInboxException.class,
                () -> service.list(USER, null, "x".repeat(65), null, null));
        assertThrows(AutonomyInboxException.class,
                () -> service.list(USER, null, null, "0", null));
        assertThrows(AutonomyInboxException.class,
                () -> service.list(USER, null, null, "101", null));
        assertThrows(AutonomyInboxException.class,
                () -> service.list(USER, null, null, null, "abc"));
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyInboxException.class,
                () -> service.list(USER, null, null, null, String.valueOf(otherId))).getStatus(),
                "cursor 必须属于当前用户");
    }

    @Test
    @DisplayName("事件落库：inbox_* 只在 agent_events 且按 user_id 隔离；task_events 无 task_id=0 新行")
    void inboxEventsStayInAgentEvents() {
        long id = inTx(() -> service.createEvent(
                eventRequest(USER, "memory_due", "scheduler", "e-1"))).event().id();
        inTx(() -> service.claim(String.valueOf(id), claimRequest("worker-a", 60)));
        inTx(() -> service.ack(String.valueOf(id), ackRequest("worker-a", "dropped", null)));
        long otherId = inTx(() -> service.createEvent(
                eventRequest(OTHER_USER, "memory_due", "scheduler", "e-2"))).event().id();

        List<String> types = jdbc.queryForList(
                "SELECT DISTINCT event_type FROM agent_events WHERE user_id = ? AND inbox_id = ?"
                        + " ORDER BY event_type",
                String.class, USER, id);
        assertEquals(List.of("inbox_dropped", "inbox_received"), types);
        Map<String, Object> row = jdbc.queryForMap(
                "SELECT user_id, goal_id, semantic_key, created_at FROM agent_events"
                        + " WHERE event_type = 'inbox_received' AND inbox_id = ?",
                id);
        assertEquals(USER, ((Number) row.get("user_id")).longValue(),
                "事件必须按 user_id 隔离");
        assertNull(row.get("goal_id"), "非提案事件 goal_id 为空");
        assertEquals("inbox:" + id + ":received", row.get("semantic_key"));
        assertNotNull(row.get("created_at"));

        // user_id 隔离：他人事件的 user_id 是他人，当前用户流中查不到
        assertEquals(OTHER_USER, jdbc.queryForObject(
                "SELECT user_id FROM agent_events WHERE event_type = 'inbox_received'"
                        + " AND inbox_id = ?", Long.class, otherId).longValue());
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE inbox_id = ? AND user_id <> ?",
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

    private static InternalAutonomyInboxEventRequest eventRequest(long userId, String eventType,
                                                                  String source, String sourceId) {
        InternalAutonomyInboxEventRequest request = new InternalAutonomyInboxEventRequest();
        request.setUserId(userId);
        request.setEventType(eventType);
        request.setSource(source);
        request.setSourceId(sourceId);
        return request;
    }

    private static InternalAutonomyInboxClaimRequest claimRequest(String claimedBy,
                                                                  int leaseSeconds) {
        InternalAutonomyInboxClaimRequest request = new InternalAutonomyInboxClaimRequest();
        request.setClaimedBy(claimedBy);
        request.setLeaseSeconds(leaseSeconds);
        return request;
    }

    private static InternalAutonomyInboxAckRequest ackRequest(String claimedBy, String outcome,
                                                              String lastError) {
        InternalAutonomyInboxAckRequest request = new InternalAutonomyInboxAckRequest();
        request.setClaimedBy(claimedBy);
        request.setOutcome(outcome);
        request.setLastError(lastError);
        return request;
    }

    private static AutonomyInboxDecisionRequest decision(String decision, String reason) {
        AutonomyInboxDecisionRequest request = new AutonomyInboxDecisionRequest();
        request.setDecision(decision);
        request.setReason(reason);
        return request;
    }

    private static long proposal(long userId, long goalId, String sourceId) {
        InternalAutonomyInboxEventRequest request =
                eventRequest(userId, "proposal", "scheduler", sourceId);
        request.setGoalId(goalId);
        request.setPayloadJson(Map.of("goal_id", goalId, "plan_hash", "hash-" + sourceId,
                "risk", "low", "summary", "待审核提案"));
        return inTx(() -> service.createEvent(request)).event().id();
    }

    private static long countRows(long userId) {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?", Long.class, userId);
        return count == null ? 0L : count;
    }

    private static long countPendingProposals(long userId, long goalId) {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_inbox WHERE user_id = ? AND event_type = 'proposal'"
                        + " AND goal_id = ? AND status = 'pending'",
                Long.class, userId, goalId);
        return count == null ? 0L : count;
    }

    private static long countEvents(String eventType, long inboxId) {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE event_type = ? AND inbox_id = ?",
                Long.class, eventType, inboxId);
        return count == null ? 0L : count;
    }

    private static List<String> concurrentClaim(long id) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        List<Future<String>> futures = new ArrayList<>();
        try {
            for (String worker : List.of("worker-x", "worker-y")) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    try {
                        inTx(() -> service.claim(String.valueOf(id), claimRequest(worker, 60)));
                        return "ok:" + worker;
                    } catch (AutonomyInboxException e) {
                        return "err:" + e.getReasonCode();
                    }
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new ArrayList<>();
            for (Future<String> future : futures) {
                results.add(future.get(10, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }
}