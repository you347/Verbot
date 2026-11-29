package com.verbot.autonomy.scheduler.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.entity.AgentInbox;
import com.verbot.autonomy.inbox.mapper.AgentInboxMapper;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.outbox.entity.AgentOutbox;
import com.verbot.autonomy.outbox.mapper.AgentOutboxMapper;
import com.verbot.autonomy.outbox.service.AutonomyOutboxService;
import com.verbot.autonomy.policy.entity.AgentPolicy;
import com.verbot.autonomy.policy.mapper.AgentPolicyMapper;
import com.verbot.autonomy.policy.eval.AutonomyPolicyEvaluator;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.autonomy.scheduler.mapper.AutonomySchedulerMapper;
import com.verbot.autonomy.trigger.service.AutonomyTaskLauncher;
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
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 调度器 RealDb 测试（K-S）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖：EXECUTE → outbox 通知 + ack done（重复运行不重复入队）；PROPOSE 同 goal pending
 * 唯一；paused/过期目标与过期事件 DROP；policy 暂停 DROP；DND DEFER 保留 pending；
 * 频率 DEFER；proposal 事件不 claim；开关关闭零副作用；坏目标不阻断后续事件。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；使用每次 JVM
 * 随机的高位 user_id（避开其它卡/并发测试对固定 user 的清理），每个用例前清理这两个
 * user 的 autonomy 四表行、{@code agent_events} 与历史哨兵 task_id=0 行。</p>
 */
class AutonomySchedulerRealDbTest {

    private static final long USER = 900_000_000_000L + (System.nanoTime() & 0x7FFFFFFFL);

    private static final long OTHER_USER = USER + 1;

    private static final String NO_DND = "{\"start\":\"00:00\",\"end\":\"00:00\"}";

    private static final DateTimeFormatter HH_MM = DateTimeFormatter.ofPattern("HH:mm");

    private static JdbcTemplate jdbc;

    private static AutonomyProperties properties;

    private static AutonomyInboxService inboxService;

    private static AutonomyOutboxService outboxService;

    private static AutonomyPolicyService policyService;

    private static AutonomyScheduler scheduler;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    private static final AtomicInteger SEQ = new AtomicInteger();

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant =
                new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, AgentInbox.class);
        TableInfoHelper.initTableInfo(assistant, AgentOutbox.class);
        TableInfoHelper.initTableInfo(assistant, AgentPolicy.class);
        TableInfoHelper.initTableInfo(assistant, AgentGoal.class);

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
            configuration.addMapper(AgentOutboxMapper.class);
            configuration.addMapper(AgentPolicyMapper.class);
            configuration.addMapper(AgentGoalMapper.class);
            configuration.addMapper(AutonomySchedulerMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);
            AgentInboxMapper inboxMapper = template.getMapper(AgentInboxMapper.class);
            AgentOutboxMapper outboxMapper = template.getMapper(AgentOutboxMapper.class);
            AgentPolicyMapper policyMapper = template.getMapper(AgentPolicyMapper.class);
            AgentGoalMapper goalMapper = template.getMapper(AgentGoalMapper.class);
            AutonomySchedulerMapper schedulerMapper =
                    template.getMapper(AutonomySchedulerMapper.class);

            properties = new AutonomyProperties();
            properties.setEnabled(true);
            properties.getScheduler().setEnabled(true);
            properties.getInbox().setClaimLimit(20);
            properties.getInbox().setLeaseSeconds(60);

            AgentEventStore agentEventStore = new AgentEventStore(jdbcTemplate);
            ObjectMapper objectMapper = new ObjectMapper();
            inboxService = new AutonomyInboxService(inboxMapper, agentEventStore, properties,
                    objectMapper);
            outboxService = new AutonomyOutboxService(outboxMapper, agentEventStore, properties,
                    objectMapper);
            policyService = new AutonomyPolicyService(policyMapper, properties, objectMapper);
            AutonomyInboxService scopedInbox = inboxService;
            scheduler = new AutonomyScheduler(properties, inboxService, outboxService,
                    policyService, goalMapper, schedulerMapper,
                    new AutonomyPolicyEvaluator(properties), objectMapper,
                    org.mockito.Mockito.mock(AutonomyTaskLauncher.class)) {
                @Override
                protected java.util.List<InternalAutonomyInboxItem> dueEvents(
                        LocalDateTime now, int limit) {
                    // 共享 verbot_test：只领本测试随机 user 的事件，避免并发用例串扰
                    return scopedInbox.listInternal(null, now.toString(), "100").events()
                            .stream()
                            .filter(event -> event.userId() != null && event.userId() == USER)
                            .toList();
                }
            };
            jdbc = jdbcTemplate;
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
        properties.setEnabled(true);
        properties.getScheduler().setEnabled(true);
        properties.getInbox().setClaimLimit(20);
        properties.getInbox().setLeaseSeconds(60);
        SEQ.set(0);
    }

    private static void cleanRows() {
        jdbc.update("DELETE FROM agent_inbox WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_outbox WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_policies WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_goals WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND user_id IN (?, ?)"
                + " AND (event_type LIKE 'inbox_%' OR event_type LIKE 'outbox_%'"
                + " OR event_type LIKE 'goal_%')", USER, OTHER_USER);
    }

    // ==================================================================
    // EXECUTE / PROPOSE
    // ==================================================================

    @Test
    @DisplayName("EXECUTE：低风险事件生成 outbox 通知并 ack done；重复运行不重复入队")
    void executeLowRiskCreatesOutboxAndAckDone() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        insertPolicy(true, "L2", null, NO_DND);
        InternalAutonomyInboxItem event = createEvent(goalId, "memory_due",
                Map.of("risk", "low"));
        long tasksBefore = count("SELECT COUNT(*) FROM tasks WHERE user_id = ?", USER);

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(1, summary.executed());
        assertEquals("done", status(event.id()));
        assertEquals(1, attempts(event.id()));
        assertNotNull(processedAt(event.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER));
        assertEquals(event.dedupeKey(), string("SELECT dedupe_key FROM agent_outbox"
                + " WHERE user_id = ?", USER));
        assertEquals("inbox", string("SELECT channel FROM agent_outbox WHERE user_id = ?",
                USER));
        assertEquals("pending", string("SELECT status FROM agent_outbox WHERE user_id = ?",
                USER));
        assertTrue(string("SELECT title FROM agent_outbox WHERE user_id = ?", USER)
                .contains("K-S 测试目标"));
        assertEquals(1, countEvents("outbox_queued"));
        assertEquals(0L, count("SELECT COUNT(*) FROM task_events"
                        + " WHERE task_id = 0 AND user_id = ?", USER),
                "K-EVENT 后调度器事件不得再写 task_events 哨兵");
        assertEquals(0, count("SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?"
                + " AND event_type = 'proposal'", USER));
        assertEquals(tasksBefore, count("SELECT COUNT(*) FROM tasks WHERE user_id = ?", USER),
                "首切片 EXECUTE 不创建任务");

        AutonomySchedulerSummary rerun = scheduler.runOnce();
        assertEquals(0, rerun.scanned());
        assertEquals(1, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER),
                "重复运行不得重复入队");
    }

    @Test
    @DisplayName("租约恢复后重跑：EXECUTE 通知按 dedupe_key 幂等，不重复入队")
    void executeRetryIsIdempotent() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        insertPolicy(true, "L2", null, NO_DND);
        InternalAutonomyInboxItem event = createEvent(goalId, "memory_due",
                Map.of("risk", "low"));
        assertEquals(1, scheduler.runOnce().executed());

        // 模拟 ack 丢失/租约过期：事件回到 pending 且可再次领取
        jdbc.update("UPDATE agent_inbox SET status = 'pending', processed_at = NULL,"
                        + " available_at = ?, claimed_by = NULL, lease_until = NULL"
                        + " WHERE id = ?", LocalDateTime.now().minusSeconds(1), event.id());

        AutonomySchedulerSummary retry = scheduler.runOnce();

        assertEquals(1, retry.executed());
        assertEquals("done", status(event.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER),
                "outbox dedupe_key 复用 inbox dedupe_key，不得重复入队");
    }

    @Test
    @DisplayName("PROPOSE：高风险生成 proposal；同 goal pending 最多 1 条")
    void proposeHighRiskIsUniquePerGoal() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        insertPolicy(true, "L2", null, NO_DND);
        InternalAutonomyInboxItem first = createEvent(goalId, "external_write",
                Map.of("risk", "high", "summary", "需要审批的外部写"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.proposed());
        assertEquals("done", status(first.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?"
                + " AND event_type = 'proposal' AND status = 'pending'", USER));
        assertEquals("scheduler", string("SELECT source FROM agent_inbox"
                + " WHERE user_id = ? AND event_type = 'proposal'", USER));
        assertEquals("inbox:" + first.id(), string("SELECT source_id FROM agent_inbox"
                + " WHERE user_id = ? AND event_type = 'proposal'", USER));
        String proposalPayload = string("SELECT payload_json FROM agent_inbox"
                + " WHERE user_id = ? AND event_type = 'proposal'", USER);
        assertTrue(proposalPayload.contains("\"risk\""));
        assertTrue(proposalPayload.contains("high"));
        assertTrue(proposalPayload.contains("需要审批的外部写"));
        assertFalse(proposalPayload.contains("\"decision\""), "新提案尚未决策");

        // 第二个触发事件：同 goal 已有 pending 提案，仍 ack done 但不新增提案
        InternalAutonomyInboxItem second = createEvent(goalId, "external_write",
                Map.of("risk", "high"));
        AutonomySchedulerSummary rerun = scheduler.runOnce();
        assertEquals(1, rerun.proposed());
        assertEquals("done", status(second.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?"
                + " AND event_type = 'proposal'", USER));

        // 租约恢复后重跑首个触发事件：提案 dedupe 命中，不新增第二条
        jdbc.update("UPDATE agent_inbox SET status = 'pending', processed_at = NULL,"
                        + " available_at = ?, claimed_by = NULL, lease_until = NULL"
                        + " WHERE id = ?", LocalDateTime.now().minusSeconds(1), first.id());
        assertEquals(1, scheduler.runOnce().proposed());
        assertEquals("done", status(first.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?"
                + " AND event_type = 'proposal'", USER));
    }

    // ==================================================================
    // DROP / DEFER
    // ==================================================================

    @Test
    @DisplayName("越界 DROP：paused/过期目标、过期事件、policy 暂停均 ack dropped")
    void outOfBoundsEventsAreDropped() {
        long tasksBefore = count("SELECT COUNT(*) FROM tasks WHERE user_id = ?", USER);
        insertPolicy(true, "L2", null, NO_DND);
        long pausedGoal = insertGoal(USER, "paused", "L2", null, null);
        InternalAutonomyInboxItem paused = createEvent(pausedGoal, "memory_due",
                Map.of("risk", "low"));
        assertEquals(1, scheduler.runOnce().dropped());
        assertEquals("dropped", status(paused.id()));
        assertEquals(1, countEvents("inbox_dropped"));

        long expiredGoal = insertGoal(USER, "active", "L2",
                LocalDateTime.now().minusHours(1), null);
        InternalAutonomyInboxItem goalExpired = createEvent(expiredGoal, "memory_due",
                Map.of("risk", "low"));
        assertEquals(1, scheduler.runOnce().dropped());
        assertEquals("dropped", status(goalExpired.id()));

        long activeGoal = insertGoal(USER, "active", "L2", null, null);
        InternalAutonomyInboxItem eventExpired = createEvent(activeGoal, "memory_due",
                Map.of("risk", "low", "expires_at",
                        LocalDateTime.now().minusMinutes(1).toString()));
        assertEquals(1, scheduler.runOnce().dropped());
        assertEquals("dropped", status(eventExpired.id()));

        jdbc.update("DELETE FROM agent_policies WHERE user_id = ?", USER);
        insertPolicy(false, "L2", null, NO_DND);
        InternalAutonomyInboxItem policyOff = createEvent(activeGoal, "memory_due",
                Map.of("risk", "low"));
        assertEquals(1, scheduler.runOnce().dropped());
        assertEquals("dropped", status(policyOff.id()));
        assertEquals(0, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER));
        assertEquals(tasksBefore, count("SELECT COUNT(*) FROM tasks WHERE user_id = ?", USER),
                "越界事件不创建任务");
    }

    @Test
    @DisplayName("DND DEFER：保留 pending、清租约、available_at 推到窗口结束")
    void deferDuringDndKeepsPending() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        LocalDateTime now = LocalDateTime.now();
        String dnd = "{\"start\":\"" + now.minusHours(1).format(HH_MM)
                + "\",\"end\":\"" + now.plusHours(1).format(HH_MM) + "\"}";
        insertPolicy(true, "L2", null, dnd);
        InternalAutonomyInboxItem event = createEvent(goalId, "memory_due",
                Map.of("risk", "low"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.deferred());
        assertEquals("pending", status(event.id()));
        assertEquals(1, attempts(event.id()));
        assertNull(claimedBy(event.id()));
        assertNull(leaseUntil(event.id()));
        assertEquals("deferred:dnd", lastError(event.id()));
        assertTrue(availableAt(event.id()).isAfter(now));
        assertEquals(0, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER));
        assertEquals(0, countEvents("inbox_dropped"));

        assertEquals(0, scheduler.runOnce().scanned(), "未到 available_at 不再领取");
    }

    @Test
    @DisplayName("频率 DEFER：近 1 小时已处理达 max_per_hour → 延后 1 小时")
    void frequencyLimitDefers() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        String dnd = "{\"start\":\"00:00\",\"end\":\"00:00\",\"max_per_hour\":1}";
        insertPolicy(true, "L2", null, dnd);
        InternalAutonomyInboxItem completed = createEvent(goalId, "memory_due",
                Map.of("risk", "low"));
        jdbc.update("UPDATE agent_inbox SET status = 'done', processed_at = ? WHERE id = ?",
                LocalDateTime.now().minusMinutes(10), completed.id());
        InternalAutonomyInboxItem event = createEvent(goalId, "memory_due",
                Map.of("risk", "low"));
        LocalDateTime before = LocalDateTime.now();

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.deferred());
        assertEquals("pending", status(event.id()));
        assertEquals("deferred:frequency_hourly", lastError(event.id()));
        assertTrue(availableAt(event.id()).isAfter(before.plusMinutes(59)));
        assertEquals(1, attempts(event.id()));
    }

    // ==================================================================
    // 开关 / proposal 事件 / 隔离
    // ==================================================================

    @Test
    @DisplayName("开关关闭：runOnce 零副作用（行不领取、不建提案/通知）")
    void switchOffIsZeroSideEffect() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        insertPolicy(true, "L2", null, NO_DND);
        InternalAutonomyInboxItem event = createEvent(goalId, "memory_due",
                Map.of("risk", "low"));

        properties.setEnabled(false);
        AutonomySchedulerSummary disabled = scheduler.runOnce();
        assertTrue(disabled.disabled());
        assertEquals("pending", status(event.id()));
        assertEquals(0, attempts(event.id()));
        assertEquals(0, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER));

        properties.setEnabled(true);
        properties.getScheduler().setEnabled(false);
        AutonomySchedulerSummary schedulerOff = scheduler.runOnce();
        assertTrue(schedulerOff.disabled());
        assertEquals("pending", status(event.id()));
        assertEquals(0, attempts(event.id()));

        properties.getScheduler().setEnabled(true);
        assertEquals(1, scheduler.runOnce().executed());
    }

    @Test
    @DisplayName("proposal 事件由用户决策：调度器不 claim、attempts 不增")
    void proposalEventsAreNotClaimed() {
        long goalId = insertGoal(USER, "active", "L2", null, null);
        insertPolicy(true, "L2", null, NO_DND);
        InternalAutonomyInboxItem proposal = createEvent(goalId, "proposal",
                Map.of("summary", "待决策提案"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(1, summary.scanned());
        assertEquals(1, summary.skipped());
        assertEquals("pending", status(proposal.id()));
        assertEquals(0, attempts(proposal.id()));
        assertNull(claimedBy(proposal.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?"
                + " AND event_type = 'proposal'", USER));
    }

    @Test
    @DisplayName("坏目标事件 DROP 后，同一轮后续合法事件仍照常执行")
    void badEventDoesNotBlockLoop() {
        long otherGoal = insertGoal(OTHER_USER, "active", "L2", null, null);
        long ownGoal = insertGoal(USER, "active", "L2", null, null);
        insertPolicy(true, "L2", null, NO_DND);
        InternalAutonomyInboxItem crossUser = createEvent(otherGoal, "memory_due",
                Map.of("risk", "low"));
        InternalAutonomyInboxItem valid = createEvent(ownGoal, "memory_due",
                Map.of("risk", "low"));

        AutonomySchedulerSummary summary = scheduler.runOnce();

        assertEquals(2, summary.scanned());
        assertEquals(1, summary.dropped());
        assertEquals(1, summary.executed());
        assertEquals("dropped", status(crossUser.id()));
        assertEquals("done", status(valid.id()));
        assertEquals(1, count("SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", USER));
    }

    // ==================================================================
    // 数据辅助
    // ==================================================================

    private static long insertGoal(long userId, String status, String level,
                                   LocalDateTime expiresAt, String budgetJson) {
        LocalDateTime now = LocalDateTime.now();
        jdbc.update("INSERT INTO agent_goals (user_id, title, status, priority,"
                        + " autonomy_level, budget_json, expires_at, version, created_at,"
                        + " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                userId, "K-S 测试目标", status, 50, level, budgetJson, expiresAt, 1,
                now, now);
        return jdbc.queryForObject("SELECT id FROM agent_goals WHERE user_id = ?"
                + " ORDER BY id DESC LIMIT 1", Long.class, userId);
    }

    private static void insertPolicy(boolean enabled, String level, String budgetJson,
                                     String dndJson) {
        LocalDateTime now = LocalDateTime.now();
        jdbc.update("INSERT INTO agent_policies (user_id, scope_type, scope_id,"
                        + " autonomy_level, allowed_tools_json, budget_json, dnd_json,"
                        + " enabled, version, created_at, updated_at)"
                        + " VALUES (?, 'user', NULL, ?, NULL, ?, ?, ?, 1, ?, ?)",
                USER, level, budgetJson, dndJson, enabled, now, now);
    }

    private static InternalAutonomyInboxItem createEvent(long goalId, String eventType,
                                                          Map<String, Object> payload) {
        InternalAutonomyInboxEventRequest request = new InternalAutonomyInboxEventRequest();
        request.setUserId(USER);
        request.setGoalId(goalId);
        request.setEventType(eventType);
        request.setSource("python");
        request.setSourceId("ks-" + SEQ.incrementAndGet());
        request.setPayloadJson(new LinkedHashMap<>(payload));
        return inboxService.createEvent(request).event();
    }

    private static String status(long id) {
        return string("SELECT status FROM agent_inbox WHERE id = ?", id);
    }

    private static int attempts(long id) {
        Integer value = jdbc.queryForObject("SELECT attempts FROM agent_inbox WHERE id = ?",
                Integer.class, id);
        return value == null ? 0 : value;
    }

    private static String claimedBy(long id) {
        return string("SELECT claimed_by FROM agent_inbox WHERE id = ?", id);
    }

    private static LocalDateTime leaseUntil(long id) {
        return jdbc.queryForObject("SELECT lease_until FROM agent_inbox WHERE id = ?",
                LocalDateTime.class, id);
    }

    private static LocalDateTime availableAt(long id) {
        return jdbc.queryForObject("SELECT available_at FROM agent_inbox WHERE id = ?",
                LocalDateTime.class, id);
    }

    private static LocalDateTime processedAt(long id) {
        return jdbc.queryForObject("SELECT processed_at FROM agent_inbox WHERE id = ?",
                LocalDateTime.class, id);
    }

    private static String lastError(long id) {
        return string("SELECT last_error FROM agent_inbox WHERE id = ?", id);
    }

    private static String string(String sql, Object... args) {
        try {
            return jdbc.queryForObject(sql, String.class, args);
        } catch (org.springframework.dao.EmptyResultDataAccessException e) {
            return null;
        }
    }

    private static long count(String sql, Object... args) {
        Long value = jdbc.queryForObject(sql, Long.class, args);
        return value == null ? 0 : value;
    }

    private static long countEvents(String eventType) {
        Long value = jdbc.queryForObject("SELECT COUNT(*) FROM agent_events"
                + " WHERE event_type = ? AND user_id = ?", Long.class, eventType, USER);
        return value == null ? 0 : value;
    }
}