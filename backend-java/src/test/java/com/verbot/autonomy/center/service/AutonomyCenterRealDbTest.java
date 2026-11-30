package com.verbot.autonomy.center.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.autonomy.center.dto.AutonomyOverviewView;
import com.verbot.autonomy.center.dto.AutonomyPauseAllData;
import com.verbot.autonomy.center.mapper.AutonomyCenterMapper;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.dto.AutonomyGoalCreateRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalView;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
import com.verbot.autonomy.goal.service.AutonomyGoalException;
import com.verbot.autonomy.goal.service.AutonomyGoalService;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxItem;
import com.verbot.autonomy.inbox.entity.AgentInbox;
import com.verbot.autonomy.inbox.mapper.AgentInboxMapper;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMarkFailedRequest;
import com.verbot.autonomy.outbox.dto.InternalAutonomyOutboxMessageRequest;
import com.verbot.autonomy.outbox.entity.AgentOutbox;
import com.verbot.autonomy.outbox.mapper.AgentOutboxMapper;
import com.verbot.autonomy.outbox.service.AutonomyOutboxService;
import com.verbot.autonomy.policy.dto.AutonomyPolicyPutRequest;
import com.verbot.autonomy.policy.entity.AgentPolicy;
import com.verbot.autonomy.policy.mapper.AgentPolicyMapper;
import com.verbot.autonomy.policy.eval.AutonomyPolicyEvaluator;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.autonomy.scheduler.mapper.AutonomySchedulerMapper;
import com.verbot.autonomy.scheduler.service.AutonomyScheduler;
import com.verbot.autonomy.scheduler.service.AutonomySchedulerSummary;
import com.verbot.autonomy.trigger.mapper.AutonomyTriggerMapper;
import com.verbot.autonomy.trigger.service.AutonomyTaskLauncher;
import com.verbot.autonomy.trigger.service.GoalTimerTrigger;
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
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Autonomy Center RealDb 测试（K-02）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖：overview 计数（goals/inbox/outbox/策略）；pause-all 幂等 + 暂停后调度器不执行
 * （事件被 DROP 且不产生 outbox 通知）+ 触发器不再产生 timer 事件；resume-all 只恢复
 * pause-all 暂停的目标、把过期 next_action_at 推到 grace 之后（不补跑）、幂等；跨用户隔离
 * 与既有 404 口径。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；使用每次 JVM 随机的
 * 高位 user_id，避免与其它用例的固定 user 冲突；每个用例前清理这两个 user 的 autonomy 五表行。</p>
 */
class AutonomyCenterRealDbTest {

    private static final long USER = 910_000_000_000L + (System.nanoTime() & 0x7FFFFFFFL);

    private static final long OTHER_USER = USER + 1;

    private static final AtomicInteger SEQ = new AtomicInteger();

    private static JdbcTemplate jdbc;

    private static AutonomyProperties properties;

    private static AgentGoalMapper goalMapper;

    private static AgentPolicyMapper policyMapper;

    private static AutonomyInboxService inboxService;

    private static AutonomyOutboxService outboxService;

    private static AutonomyPolicyService policyService;

    private static AutonomyGoalService goalService;

    private static AutonomyCenterService centerService;

    private static AutonomyScheduler scheduler;

    private static GoalTimerTrigger timerTrigger;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant =
                new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, AgentGoal.class);
        TableInfoHelper.initTableInfo(assistant, AgentPolicy.class);
        TableInfoHelper.initTableInfo(assistant, AgentInbox.class);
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
            configuration.addMapper(AgentGoalMapper.class);
            configuration.addMapper(AgentPolicyMapper.class);
            configuration.addMapper(AgentInboxMapper.class);
            configuration.addMapper(AgentOutboxMapper.class);
            configuration.addMapper(AutonomyCenterMapper.class);
            configuration.addMapper(AutonomySchedulerMapper.class);
            configuration.addMapper(AutonomyTriggerMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);

            goalMapper = template.getMapper(AgentGoalMapper.class);
            policyMapper = template.getMapper(AgentPolicyMapper.class);
            AgentInboxMapper inboxMapper = template.getMapper(AgentInboxMapper.class);
            AgentOutboxMapper outboxMapper = template.getMapper(AgentOutboxMapper.class);
            AutonomyCenterMapper centerMapper = template.getMapper(AutonomyCenterMapper.class);
            AutonomySchedulerMapper schedulerMapper =
                    template.getMapper(AutonomySchedulerMapper.class);
            AutonomyTriggerMapper triggerMapper = template.getMapper(AutonomyTriggerMapper.class);

            properties = new AutonomyProperties();
            properties.setEnabled(true);
            properties.getScheduler().setEnabled(true);
            properties.getInbox().setClaimLimit(20);
            properties.getInbox().setLeaseSeconds(60);
            properties.getOutbox().setMaxAttempts(3);
            properties.getResume().setGraceMinutes(5);

            AgentEventStore agentEventStore = new AgentEventStore(jdbcTemplate);
            ObjectMapper objectMapper = new ObjectMapper();
            inboxService = new AutonomyInboxService(inboxMapper, agentEventStore, properties,
                    objectMapper);
            outboxService = new AutonomyOutboxService(outboxMapper, agentEventStore, properties,
                    objectMapper);
            policyService = new AutonomyPolicyService(policyMapper, properties, objectMapper);
            goalService = new AutonomyGoalService(goalMapper, agentEventStore, properties,
                    objectMapper);
            centerService = new AutonomyCenterService(centerMapper, policyMapper, policyService,
                    agentEventStore, properties, objectMapper);

            AutonomyInboxService scopedInbox = inboxService;
            scheduler = new AutonomyScheduler(properties, inboxService, outboxService,
                    policyService, goalMapper, schedulerMapper,
                    new AutonomyPolicyEvaluator(properties), objectMapper,
                    org.mockito.Mockito.mock(AutonomyTaskLauncher.class)) {
                @Override
                protected List<InternalAutonomyInboxItem> dueEvents(LocalDateTime now, int limit) {
                    // 共享 verbot_test：只领本测试随机 user 的事件，避免并发用例串扰
                    return scopedInbox.listInternal(null, now.toString(), "100").events()
                            .stream()
                            .filter(event -> event.userId() != null && event.userId() == USER)
                            .toList();
                }
            };
            timerTrigger = new GoalTimerTrigger(properties, triggerMapper, inboxService);

            jdbc = jdbcTemplate;
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanupAll() {
        if (!dbAvailable) {
            return;
        }
        clearRows();
    }

    @BeforeEach
    void requireDb() {
        Assumptions.assumeTrue(dbAvailable, "RealDb 不可用：" + unavailableReason);
        clearRows();
    }

    private static void clearRows() {
        for (long userId : new long[]{USER, OTHER_USER}) {
            jdbc.update("DELETE FROM agent_outbox WHERE user_id = ?", userId);
            jdbc.update("DELETE FROM agent_inbox WHERE user_id = ?", userId);
            jdbc.update("DELETE FROM agent_events WHERE user_id = ?", userId);
            jdbc.update("DELETE FROM agent_goals WHERE user_id = ?", userId);
            jdbc.update("DELETE FROM agent_policies WHERE user_id = ?", userId);
        }
    }

    // ==================================================================
    // overview
    // ==================================================================

    @Test
    @DisplayName("overview：目标/提案/收件箱/Outbox 计数与策略字段来自真实行")
    void overviewCountsRealRows() {
        LocalDateTime now = LocalDateTime.now();
        AgentGoal active1 = createGoal(USER, "active-1", now.plusHours(1));
        createGoal(USER, "active-2", now.plusHours(3));
        AgentGoal manualPaused = createGoal(USER, "paused-1", null);
        patchStatus(USER, manualPaused.getId(), "paused");

        createInboxEvent(USER, active1.getId(), "proposal", "p1");
        // 同 goal 只允许 1 条 pending 提案（K-J2），第二条挂到另一个目标
        createInboxEvent(USER, manualPaused.getId(), "proposal", "p2");
        createInboxEvent(USER, active1.getId(), "timer", "t1");

        enqueueOutbox(USER, "inbox", "待投递");
        String failedId = enqueueOutbox(USER, "ws", "失败一次");
        markFailedOnce(failedId, true);
        String deadId = enqueueOutbox(USER, "daymind", "永久失败");
        markFailedOnce(deadId, false);

        AutonomyOverviewView overview = centerService.overview(USER);

        assertEquals(2, overview.activeGoals());
        assertEquals(1, overview.pausedGoals());
        assertEquals(2, overview.pendingProposals());
        assertEquals(3, overview.pendingInbox());
        assertEquals(1, overview.pendingOutbox());
        assertEquals(1, overview.failedOutbox());
        assertEquals(1, overview.deadOutbox());
        assertFalse(overview.autonomyPaused());
        assertEquals("L2", overview.autonomyLevel());
        assertNotNull(overview.dndJson());
        assertEquals("22:00", overview.dndJson().get("start"));
        assertEquals(active1.getNextActionAt(), overview.nextActionAt());
    }

    @Test
    @DisplayName("overview：无策略行时返回默认 L2 / enabled=true / 默认 DND，且不写库")
    void overviewUsesDefaultPolicyWithoutRow() {
        long policyRows = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_policies WHERE user_id = ?", Long.class, USER);

        AutonomyOverviewView overview = centerService.overview(USER);

        assertEquals(0, policyRows);
        assertEquals(0, overview.activeGoals());
        assertFalse(overview.autonomyPaused());
        assertEquals("L2", overview.autonomyLevel());
        assertEquals("08:00", overview.dndJson().get("end"));
        assertNull(overview.nextActionAt());
        assertEquals(0, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_policies WHERE user_id = ?", Long.class, USER));
    }

    // ==================================================================
    // pause-all
    // ==================================================================

    @Test
    @DisplayName("pause-all：真实改状态 + 策略 enabled=false + 幂等；暂停后调度器不执行、触发器不再产事件")
    void pauseAllStopsExecutionAndIsIdempotent() {
        LocalDateTime now = LocalDateTime.now();
        AgentGoal first = createGoal(USER, "auto-1", now.minusMinutes(10));
        createGoal(USER, "auto-2", now.minusMinutes(5));
        AgentGoal manualPaused = createGoal(USER, "manual", null);
        patchStatus(USER, manualPaused.getId(), "paused");

        // 暂停前已有到期事件：暂停后必须被丢弃而不是执行
        createInboxEvent(USER, first.getId(), "timer", "due-before-pause");

        AutonomyPauseAllData paused = centerService.pauseAll(USER);
        assertTrue(paused.paused());
        assertEquals(2, paused.affectedGoals());
        assertEquals(1, paused.affectedPolicies());

        assertEquals("paused", goalMapper.selectOwned(first.getId(), USER).getStatus());
        assertEquals("paused", goalMapper.selectOwned(manualPaused.getId(), USER).getStatus());
        assertEquals("pause_all", goalMapper.selectOwned(first.getId(), USER).getPausedBy(),
                "pause-all 必须写正式列 paused_by=pause_all");
        assertEquals("user", goalMapper.selectOwned(manualPaused.getId(), USER).getPausedBy(),
                "用户手动暂停写 paused_by=user，resume-all 不会误恢复");
        assertFalse(policyService.get(USER).enabled());

        AutonomyOverviewView overview = centerService.overview(USER);
        assertEquals(0, overview.activeGoals());
        assertEquals(3, overview.pausedGoals());
        assertTrue(overview.autonomyPaused());

        // 幂等：重复调用 200、affected=0、版本不重复递增
        Integer versionBefore = goalMapper.selectOwned(first.getId(), USER).getVersion();
        AutonomyPauseAllData pausedAgain = centerService.pauseAll(USER);
        assertTrue(pausedAgain.paused());
        assertEquals(0, pausedAgain.affectedGoals());
        assertEquals(0, pausedAgain.affectedPolicies());
        assertEquals(versionBefore, goalMapper.selectOwned(first.getId(), USER).getVersion());

        // 调度器：事件被 DROP，不产生 outbox 通知
        AutonomySchedulerSummary summary = scheduler.runOnce();
        assertEquals(1, summary.scanned());
        assertEquals(1, summary.dropped());
        assertEquals(0, summary.executed());
        assertEquals("dropped", jdbc.queryForObject(
                "SELECT status FROM agent_inbox WHERE user_id = ? AND event_type = 'timer'"
                        + " ORDER BY id DESC LIMIT 1", String.class, USER));
        assertEquals(0, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_outbox WHERE user_id = ?", Long.class, USER));

        // 触发器：paused 目标不在 selectDueGoals 口径内，不再产生 timer 事件
        long inboxBefore = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?", Long.class, USER);
        timerTrigger.runOnce();
        long inboxAfter = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_inbox WHERE user_id = ?", Long.class, USER);
        assertEquals(inboxBefore, inboxAfter);
        assertEquals("paused", goalMapper.selectOwned(first.getId(), USER).getStatus());
    }

    // ==================================================================
    // resume-all
    // ==================================================================

    @Test
    @DisplayName("resume-all：只恢复 pause-all 暂停的目标；过期 next_action_at 推到 grace 后（不补跑）；幂等")
    void resumeAllOnlyResumesMarkedGoalsAndDoesNotCatchUp() {
        LocalDateTime now = LocalDateTime.now();
        AgentGoal marked = createGoal(USER, "marked", now.minusHours(1));
        AgentGoal manual = createGoal(USER, "manual", now.minusHours(1));
        patchStatus(USER, manual.getId(), "paused");

        AutonomyPauseAllData paused = centerService.pauseAll(USER);
        assertEquals(1, paused.affectedGoals()); // 只有 marked 是 active
        assertTrue(paused.paused());

        AutonomyPauseAllData resumed = centerService.resumeAll(USER);
        assertFalse(resumed.paused());
        assertEquals(1, resumed.affectedGoals());
        assertEquals(1, resumed.affectedPolicies());

        AgentGoal resumedGoal = goalMapper.selectOwned(marked.getId(), USER);
        assertEquals("active", resumedGoal.getStatus());
        assertNull(resumedGoal.getPausedBy(), "恢复后必须清空 paused_by");
        assertTrue(resumedGoal.getNextActionAt().isAfter(now.plusMinutes(4)),
                "过期 next_action_at 应推到 grace 之后，避免恢复瞬间补跑");
        assertEquals("paused", goalMapper.selectOwned(manual.getId(), USER).getStatus(),
                "用户手动暂停的目标不得被 resume-all 恢复");
        assertEquals("user", goalMapper.selectOwned(manual.getId(), USER).getPausedBy());
        assertTrue(policyService.get(USER).enabled());

        // 不补跑：触发器扫描不会为恢复的目标生成 timer 事件
        timerTrigger.runOnce();
        assertEquals(0, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_inbox WHERE user_id = ? AND goal_id = ?",
                Long.class, USER, marked.getId()));

        // 幂等：再恢复一次 affected=0，且不重复递增版本
        Integer version = goalMapper.selectOwned(marked.getId(), USER).getVersion();
        AutonomyPauseAllData resumedAgain = centerService.resumeAll(USER);
        assertEquals(0, resumedAgain.affectedGoals());
        assertEquals(0, resumedAgain.affectedPolicies());
        assertEquals(version, goalMapper.selectOwned(marked.getId(), USER).getVersion());
        assertEquals("paused", goalMapper.selectOwned(manual.getId(), USER).getStatus());
    }

    @Test
    @DisplayName("resume-all：无策略行时视为默认启用，不凭空建行")
    void resumeAllWithoutPolicyRowDoesNotCreateOne() {
        AutonomyPauseAllData resumed = centerService.resumeAll(USER);

        assertEquals(0, resumed.affectedPolicies());
        assertEquals(0, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_policies WHERE user_id = ?", Long.class, USER));
    }

    // ==================================================================
    // 越权 / 404 口径
    // ==================================================================

    @Test
    @DisplayName("跨用户：pause-all/resume-all 只改自己的行；他人目标与策略不变，越权仍按既有 404")
    void crossUserIsolation() {
        LocalDateTime now = LocalDateTime.now();
        AgentGoal otherGoal = createGoal(OTHER_USER, "other-active", now.minusMinutes(1));
        AutonomyPolicyPutRequest otherPolicyRequest = new AutonomyPolicyPutRequest();
        otherPolicyRequest.setEnabled(true);
        policyService.put(OTHER_USER, otherPolicyRequest);

        AgentGoal mine = createGoal(USER, "mine", now.minusMinutes(1));

        centerService.pauseAll(USER);

        assertEquals("active", goalMapper.selectOwned(otherGoal.getId(), OTHER_USER).getStatus());
        assertTrue(policyService.get(OTHER_USER).enabled());
        AutonomyOverviewView otherOverview = centerService.overview(OTHER_USER);
        assertFalse(otherOverview.autonomyPaused());
        assertEquals(1, otherOverview.activeGoals());

        centerService.resumeAll(USER);

        assertEquals("active", goalMapper.selectOwned(otherGoal.getId(), OTHER_USER).getStatus());
        assertEquals("active", goalMapper.selectOwned(mine.getId(), USER).getStatus());

        // 既有口径核实：跨用户读目标仍是 404（不枚举）
        AutonomyGoalException notFound = assertThrows(AutonomyGoalException.class,
                () -> goalService.get(OTHER_USER, String.valueOf(mine.getId())));
        assertEquals(404, notFound.getStatus().value());
    }

    // ==================================================================
    // 夹具
    // ==================================================================

    private static AgentGoal createGoal(long userId, String title, LocalDateTime nextActionAt) {
        AutonomyGoalCreateRequest request = new AutonomyGoalCreateRequest();
        request.setTitle(title + " #" + SEQ.incrementAndGet());
        request.setObjective("K-02 夹具");
        request.setNextActionAt(nextActionAt);
        AutonomyGoalView view = goalService.create(userId, request);
        return goalMapper.selectOwned(view.id(), userId);
    }

    private static void patchStatus(long userId, long goalId, String status) {
        AutonomyGoalPatchRequest request = new AutonomyGoalPatchRequest();
        request.setStatus(status);
        goalService.patch(userId, String.valueOf(goalId), request);
    }

    private static InternalAutonomyInboxEventData createInboxEvent(long userId, Long goalId,
                                                                   String eventType,
                                                                   String sourceId) {
        InternalAutonomyInboxEventRequest request = new InternalAutonomyInboxEventRequest();
        request.setUserId(userId);
        request.setGoalId(goalId);
        request.setEventType(eventType);
        request.setSource("k02-test");
        request.setSourceId(sourceId + "-" + SEQ.incrementAndGet());
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("goal_id", goalId);
        payload.put("risk", "low");
        request.setPayloadJson(payload);
        return inboxService.createEvent(request);
    }

    private static String enqueueOutbox(long userId, String channel, String title) {
        InternalAutonomyOutboxMessageRequest request = new InternalAutonomyOutboxMessageRequest();
        request.setUserId(userId);
        request.setChannel(channel);
        request.setPriority("normal");
        request.setTitle(title);
        request.setBody("正文只留 outbox");
        request.setDedupeKey(String.format("%064x", SEQ.incrementAndGet() + 1000));
        return String.valueOf(outboxService.createMessage(request).message().id());
    }

    private static void markFailedOnce(String id, boolean retryable) {
        InternalAutonomyOutboxMarkFailedRequest request =
                new InternalAutonomyOutboxMarkFailedRequest();
        request.setErrorMessage("k02 test failure");
        request.setRetryable(retryable);
        outboxService.markFailed(id, request);
    }
}
