package com.verbot.autonomy.goal.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.goal.dto.AutonomyGoalCreateRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalListData;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalView;
import com.verbot.autonomy.goal.entity.AgentGoal;
import com.verbot.autonomy.goal.mapper.AgentGoalMapper;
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
import java.util.function.Supplier;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Autonomy 目标 RealDb 测试（K-J1）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖 Gate：CRUD / 状态机与幂等 / 乐观锁 / active 上限 / 越权 404 / 事件同事务与
 * payload 对拍。事务边界用 {@link TransactionTemplate} 显式模拟生产 {@code @Transactional}
 * （手工装配、无 Spring 容器，与 HarnessJobRealDbTest 同法）。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例前清空
 * 测试用户的 {@code agent_events} 与历史残留的哨兵 {@code task_id=0} goal_* 事件，
 * 不触碰基线用户/其它业务行。K-EVENT 后 goal_* 只落 {@code agent_events}（按 user_id 隔离），
 * 用例显式断言 {@code task_events} 不再新增 task_id=0 行。</p>
 */
class AutonomyGoalRealDbTest {

    private static final long USER = RealDbTestSupport.BASELINE_USER_ID;

    private static final long OTHER_USER = RealDbTestSupport.OTHER_USER_ID;

    private static final List<String> GOAL_EVENT_TYPES = List.of("goal_created", "goal_updated",
            "goal_paused", "goal_resumed", "goal_achieved", "goal_abandoned");

    private static JdbcTemplate jdbc;

    private static AgentGoalMapper mapper;

    private static AutonomyGoalService service;

    private static AutonomyProperties properties;

    private static TransactionTemplate tx;

    private static final ObjectMapper JSON = new ObjectMapper();

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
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
            configuration.addMapper(AgentGoalMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(AgentGoalMapper.class);
            jdbc = jdbcTemplate;

            properties = new AutonomyProperties();
            properties.getGoals().setMaxActivePerUser(5);
            service = new AutonomyGoalService(mapper, new AgentEventStore(jdbcTemplate),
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
        jdbc.update("DELETE FROM agent_goals WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)"
                + " AND event_type LIKE 'goal_%'", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'goal_%'");
        jdbc.update("DELETE FROM task_event_streams WHERE stream_id = ?", "task:0");
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        jdbc.update("DELETE FROM agent_goals WHERE user_id IN (?, ?)", USER, OTHER_USER);
        jdbc.update("DELETE FROM agent_events WHERE user_id IN (?, ?)"
                + " AND event_type LIKE 'goal_%'", USER, OTHER_USER);
        jdbc.update("DELETE FROM task_events WHERE task_id = 0 AND event_type LIKE 'goal_%'");
        jdbc.update("DELETE FROM task_event_streams WHERE stream_id = ?", "task:0");
        properties.setEnabled(false);
        properties.getGoals().setMaxActivePerUser(5);
    }

    // ==================================================================
    // CRUD + 事件
    // ==================================================================

    @Test
    @DisplayName("创建：归属只取 userId、status=active/version=1、同事务一条 goal_created")
    void createPersistsAndEmitsGoalCreated() {
        AutonomyGoalCreateRequest request = new AutonomyGoalCreateRequest();
        request.setTitle("  发布风险跟踪  ");
        request.setObjective("   ");
        request.setSuccessCriteria("全部阻塞项关闭");
        request.setBudgetJson(Map.of("tokens", 1000, "minutes", 30));
        request.setNextActionAt(LocalDateTime.of(2026, 12, 1, 8, 30));
        request.setExpiresAt(LocalDateTime.of(2026, 12, 31, 23, 59));

        // 默认 enabled=false 只关调度，不阻止 CRUD
        AutonomyGoalView created = inTx(() -> service.create(USER, request));

        assertNotNull(created.id());
        assertEquals("active", created.status());
        assertEquals(1, created.version());
        assertEquals(50, created.priority());
        assertEquals("L2", created.autonomyLevel());
        assertEquals("发布风险跟踪", created.title());
        assertNull(created.objective(), "空白 objective 归一为 null");
        assertEquals("全部阻塞项关闭", created.successCriteria());
        assertEquals(1000, created.budgetJson().get("tokens"));
        assertNotNull(created.createdAt());
        assertNotNull(created.updatedAt());

        AgentGoal row = mapper.selectById(created.id());
        assertNotNull(row);
        assertEquals(USER, row.getUserId(), "归属只能来自 JWT userId");
        assertEquals("active", row.getStatus());

        assertEquals(1, countEvents("goal_created", created.id()));
        Map<String, Object> payload = latestPayload("goal_created", created.id());
        assertEquals(String.valueOf(created.id()), String.valueOf(payload.get("goal_id")));
        assertEquals("active", payload.get("status"));
        assertFalse(payload.containsKey("user_id"), "payload 不得含正文/归属以外的字段");

        Map<String, Object> eventRow = jdbc.queryForMap(
                "SELECT user_id, goal_id, semantic_key, created_at FROM agent_events"
                        + " WHERE event_type = 'goal_created' AND goal_id = ?",
                created.id());
        assertEquals(USER, ((Number) eventRow.get("user_id")).longValue(),
                "事件必须按 JWT userId 隔离");
        assertEquals(created.id(), ((Number) eventRow.get("goal_id")).longValue());
        assertEquals("goal:" + created.id() + ":created", eventRow.get("semantic_key"));
        assertNotNull(eventRow.get("created_at"));
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id = 0", Long.class),
                "K-EVENT 后不得再写 task_events 哨兵 task_id=0");

        AutonomyGoalView detail = service.get(USER, String.valueOf(created.id()));
        assertEquals(created, detail);
    }

    // ==================================================================
    // 状态机 / 幂等
    // ==================================================================

    @Test
    @DisplayName("状态机：pause/resume/abandon 幂等；相同状态不递增 version、不重复发事件；终态不可逆")
    void stateMachineIsIdempotent() {
        long id = createGoal("状态机目标").id();

        AutonomyGoalView paused = inTx(() -> service.patch(USER, String.valueOf(id),
                patchStatus("paused")));
        assertEquals("paused", paused.status());
        assertEquals(2, paused.version());
        assertEquals(1, countEvents("goal_paused", id));

        AutonomyGoalView pausedAgain = inTx(() -> service.patch(USER, String.valueOf(id),
                patchStatus("paused")));
        assertEquals(2, pausedAgain.version(), "重复相同状态幂等，version 不增");
        assertEquals(1, countEvents("goal_paused", id), "幂等不重复发事件");

        AutonomyGoalView resumed = inTx(() -> service.patch(USER, String.valueOf(id),
                patchStatus("active")));
        assertEquals("active", resumed.status());
        assertEquals(3, resumed.version());
        assertEquals(1, countEvents("goal_resumed", id));

        AutonomyGoalView resumedAgain = inTx(() -> service.patch(USER, String.valueOf(id),
                patchStatus("active")));
        assertEquals(3, resumedAgain.version());
        assertEquals(1, countEvents("goal_resumed", id));

        AutonomyGoalView abandoned = inTx(() -> service.patch(USER, String.valueOf(id),
                patchStatus("abandoned")));
        assertEquals("abandoned", abandoned.status());
        assertEquals(4, abandoned.version());
        assertEquals(1, countEvents("goal_abandoned", id));

        AutonomyGoalView abandonedAgain = inTx(() -> service.patch(USER, String.valueOf(id),
                patchStatus("abandoned")));
        assertEquals(4, abandonedAgain.version());
        assertEquals(1, countEvents("goal_abandoned", id));

        AutonomyGoalException terminal = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(USER, String.valueOf(id), patchStatus("active"))));
        assertEquals("AUTONOMY_GOAL_STATE_CONFLICT", terminal.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, terminal.getStatus());

        // paused → achieved 不在契约允许集合内
        long pausedId = createGoal("暂停后完成").id();
        inTx(() -> service.patch(USER, String.valueOf(pausedId), patchStatus("paused")));
        AutonomyGoalException illegal = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(USER, String.valueOf(pausedId),
                        patchStatus("achieved"))));
        assertEquals("AUTONOMY_GOAL_STATE_CONFLICT", illegal.getReasonCode());

        // active → achieved 合法
        long achievedId = createGoal("直接完成").id();
        AutonomyGoalView achieved = inTx(() -> service.patch(USER, String.valueOf(achievedId),
                patchStatus("achieved")));
        assertEquals("achieved", achieved.status());
        assertEquals(1, countEvents("goal_achieved", achievedId));
        assertEquals(0, countEvents("goal_updated", achievedId),
                "仅状态变化时只发对应 goal_* 事件");
    }

    // ==================================================================
    // 乐观锁
    // ==================================================================

    @Test
    @DisplayName("乐观锁：旧 version 409 AUTONOMY_VERSION_CONFLICT；未带 version 时服务端 +1")
    void optimisticLock() {
        long id = createGoal("乐观锁目标").id();

        AutonomyGoalPatchRequest stale = new AutonomyGoalPatchRequest();
        stale.setTitle("不应生效");
        stale.setVersion(99);
        AutonomyGoalException conflict = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(USER, String.valueOf(id), stale)));
        assertEquals("AUTONOMY_VERSION_CONFLICT", conflict.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, conflict.getStatus());
        assertEquals("乐观锁目标", service.get(USER, String.valueOf(id)).title());

        AutonomyGoalPatchRequest fresh = new AutonomyGoalPatchRequest();
        fresh.setTitle("第一轮标题");
        fresh.setVersion(1);
        AutonomyGoalView updated = inTx(() -> service.patch(USER, String.valueOf(id), fresh));
        assertEquals(2, updated.version());
        assertEquals("第一轮标题", updated.title());
        assertEquals(1, countEvents("goal_updated", id));
        Map<String, Object> payload = latestPayload("goal_updated", id);
        assertEquals("2", String.valueOf(payload.get("version")));
        assertEquals("active", payload.get("status"));

        AutonomyGoalException replay = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(USER, String.valueOf(id), fresh)));
        assertEquals("AUTONOMY_VERSION_CONFLICT", replay.getReasonCode());

        AutonomyGoalPatchRequest noVersion = new AutonomyGoalPatchRequest();
        noVersion.setTitle("第二轮标题");
        AutonomyGoalView updatedAgain = inTx(() -> service.patch(USER, String.valueOf(id),
                noVersion));
        assertEquals(3, updatedAgain.version());
        assertEquals(2, countEvents("goal_updated", id), "每次实际变更一条 goal_updated");
    }

    // ==================================================================
    // active 上限
    // ==================================================================

    @Test
    @DisplayName("active 上限：默认配置 5；超限 409；pause 释放名额后可继续创建")
    void activeLimit() {
        properties.getGoals().setMaxActivePerUser(2);

        long first = createGoal("目标一").id();
        createGoal("目标二");

        AutonomyGoalException exceeded = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.create(USER, createRequest("目标三"))));
        assertEquals("AUTONOMY_GOAL_LIMIT_EXCEEDED", exceeded.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, exceeded.getStatus());
        assertEquals(2, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_goals WHERE user_id = ?", Long.class, USER));

        inTx(() -> service.patch(USER, String.valueOf(first), patchStatus("paused")));
        AutonomyGoalView third = createGoal("目标三");
        assertEquals("active", third.status());

        AutonomyGoalException achievedThenCreate = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.create(USER, createRequest("目标四"))));
        assertEquals("AUTONOMY_GOAL_LIMIT_EXCEEDED", achievedThenCreate.getReasonCode());

        // abandoned/achieved 同样释放 active 名额
        inTx(() -> service.patch(USER, String.valueOf(third.id()), patchStatus("abandoned")));
        createGoal("目标四");

        // 其它用户不受影响（上限按 user_id 计数）
        createGoal(OTHER_USER, "他人目标");
    }

    // ==================================================================
    // 越权 / 列表
    // ==================================================================

    @Test
    @DisplayName("越权：他人目标 GET/PATCH 404，列表不返回他人行")
    void crossUserIs404() {
        long id = createGoal("私有目标").id();

        AutonomyGoalException get = assertThrows(AutonomyGoalException.class,
                () -> service.get(OTHER_USER, String.valueOf(id)));
        assertEquals(HttpStatus.NOT_FOUND, get.getStatus());
        assertEquals(40401, get.getCode());

        AutonomyGoalException patch = assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(OTHER_USER, String.valueOf(id),
                        patchStatus("paused"))));
        assertEquals(HttpStatus.NOT_FOUND, patch.getStatus());

        AutonomyGoalListData otherList = service.list(OTHER_USER, null, null, null);
        assertTrue(otherList.items().isEmpty(), "列表不得返回他人目标");
        assertEquals(1, service.list(USER, null, null, null).items().size());

        AutonomyGoalException missing = assertThrows(AutonomyGoalException.class,
                () -> service.get(USER, "99999999"));
        assertEquals(HttpStatus.NOT_FOUND, missing.getStatus());
    }

    @Test
    @DisplayName("列表：created_at DESC,id DESC 分页；status 过滤；非法参数 400；跨用户 cursor 400")
    void listPaginationAndValidation() {
        long first = createGoal("列表一").id();
        createGoal("列表二");
        long third = createGoal("列表三").id();
        long otherGoal = createGoal(OTHER_USER, "他人目标").id();
        inTx(() -> service.patch(USER, String.valueOf(third), patchStatus("paused")));

        AutonomyGoalListData page1 = service.list(USER, null, "2", null);
        assertEquals(2, page1.items().size());
        assertNotNull(page1.nextCursor());
        assertEquals("列表三", page1.items().get(0).title(), "created_at DESC,id DESC");

        AutonomyGoalListData page2 = service.list(USER, null, "2", page1.nextCursor());
        assertEquals(1, page2.items().size());
        assertNull(page2.nextCursor());

        AutonomyGoalListData paused = service.list(USER, "paused", null, null);
        assertEquals(1, paused.items().size());
        assertEquals(third, paused.items().get(0).id());

        assertThrows(AutonomyGoalException.class,
                () -> service.list(USER, "done", null, null));
        assertThrows(AutonomyGoalException.class,
                () -> service.list(USER, null, "0", null));
        assertThrows(AutonomyGoalException.class,
                () -> service.list(USER, null, "101", null));
        assertThrows(AutonomyGoalException.class,
                () -> service.list(USER, null, "abc", null));
        assertThrows(AutonomyGoalException.class,
                () -> service.list(USER, null, null, "abc"));
        assertThrows(AutonomyGoalException.class,
                () -> service.list(USER, null, null, String.valueOf(otherGoal)),
                "cursor 必须属于当前用户");
        assertTrue(service.list(USER, null, null, null).items().stream()
                .anyMatch(item -> item.id() == first));
    }

    // ==================================================================
    // 字段更新 / 清空
    // ==================================================================

    @Test
    @DisplayName("字段更新：title/success_criteria/priority/budget/expires_at；显式 null 清空；发 goal_updated")
    void patchFieldsAndClear() {
        AutonomyGoalCreateRequest create = createRequest("字段更新目标");
        create.setSuccessCriteria("初始标准");
        create.setBudgetJson(Map.of("tokens", 10));
        create.setExpiresAt(LocalDateTime.of(2026, 12, 31, 23, 59));
        long id = inTx(() -> service.create(USER, create)).id();

        AutonomyGoalPatchRequest patch = new AutonomyGoalPatchRequest();
        patch.setTitle("字段更新目标 v2");
        patch.setSuccessCriteria(null);
        patch.setPriority(80);
        patch.setAutonomyLevel("L3");
        patch.setBudgetJson(null);
        patch.setExpiresAt(null);
        AutonomyGoalView updated = inTx(() -> service.patch(USER, String.valueOf(id), patch));

        assertEquals("字段更新目标 v2", updated.title());
        assertNull(updated.successCriteria());
        assertEquals(80, updated.priority());
        assertEquals("L3", updated.autonomyLevel());
        assertNull(updated.budgetJson());
        assertNull(updated.expiresAt());
        assertEquals(2, updated.version());
        assertEquals(1, countEvents("goal_updated", id));
        assertEquals(1, countEvents("goal_created", id));

        AgentGoal row = mapper.selectById(id);
        assertNull(row.getSuccessCriteria());
        assertNull(row.getBudgetJson());
        assertNull(row.getExpiresAt());
        assertEquals("L3", row.getAutonomyLevel());

        // 再写回非空 JSON / 文本，覆盖 JSON 列的条件 UPDATE 路径
        AutonomyGoalPatchRequest restore = new AutonomyGoalPatchRequest();
        restore.setSuccessCriteria("恢复标准");
        restore.setBudgetJson(Map.of("tokens", 99, "minutes", 5));
        AutonomyGoalView restored = inTx(() -> service.patch(USER, String.valueOf(id), restore));
        assertEquals("恢复标准", restored.successCriteria());
        assertEquals(99, restored.budgetJson().get("tokens"));
        assertEquals(3, restored.version());
        assertEquals(2, countEvents("goal_updated", id));
    }

    @Test
    @DisplayName("非法输入：id/limit/status/level/version 400；未知字段不影响其它字段")
    void invalidInputsAre400() {
        long id = createGoal("参数校验").id();

        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyGoalException.class,
                () -> service.get(USER, "abc")).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyGoalException.class,
                () -> service.get(USER, "0")).getStatus());

        AutonomyGoalCreateRequest badLevel = createRequest("level 非法");
        badLevel.setAutonomyLevel("L9");
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.create(USER, badLevel))).getStatus());

        AutonomyGoalCreateRequest blankTitle = createRequest("   ");
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.create(USER, blankTitle))).getStatus());

        AutonomyGoalPatchRequest badVersion = new AutonomyGoalPatchRequest();
        badVersion.setVersion(0);
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(USER, String.valueOf(id), badVersion))).getStatus());

        AutonomyGoalPatchRequest badStatus = patchStatus("done");
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(AutonomyGoalException.class,
                () -> inTx(() -> service.patch(USER, String.valueOf(id), badStatus))).getStatus());

        // 空 PATCH = 无变化：200 原样返回，不递增 version、不写事件
        AutonomyGoalView unchanged = inTx(() -> service.patch(USER, String.valueOf(id),
                new AutonomyGoalPatchRequest()));
        assertEquals(1, unchanged.version());
        assertEquals(1, countEvents("goal_created", id));
        assertEquals(0, countEvents("goal_updated", id));
    }

    // ==================================================================
    // 辅助
    // ==================================================================

    private static <T> T inTx(Supplier<T> action) {
        return tx.execute(status -> action.get());
    }

    private static AutonomyGoalCreateRequest createRequest(String title) {
        AutonomyGoalCreateRequest request = new AutonomyGoalCreateRequest();
        request.setTitle(title);
        return request;
    }

    private static AutonomyGoalView createGoal(String title) {
        return createGoal(USER, title);
    }

    private static AutonomyGoalView createGoal(long userId, String title) {
        return inTx(() -> service.create(userId, createRequest(title)));
    }

    private static AutonomyGoalPatchRequest patchStatus(String status) {
        AutonomyGoalPatchRequest request = new AutonomyGoalPatchRequest();
        request.setStatus(status);
        return request;
    }

    private static long countEvents(String eventType, long goalId) {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE event_type = ? AND goal_id = ?",
                Long.class, eventType, goalId);
        return count == null ? 0L : count;
    }

    private static Map<String, Object> latestPayload(String eventType, long goalId) {
        String payload = jdbc.queryForObject(
                "SELECT payload_json FROM agent_events WHERE event_type = ? AND goal_id = ?"
                        + " ORDER BY id DESC LIMIT 1",
                String.class, eventType, goalId);
        assertNotNull(payload, "缺少事件：" + eventType + " goal=" + goalId);
        return JSON.readValue(payload, Map.class);
    }

    /** 明确断言用：goal_* 只落 agent_events（按 user_id 隔离），task_events 不再新增。 */
    @Test
    @DisplayName("事件落库：goal_* 只在 agent_events 且按 user_id 隔离；task_events 无 task_id=0 新行")
    void goalEventsStayInAgentEvents() {
        long id = createGoal("事件落库").id();
        inTx(() -> service.patch(USER, String.valueOf(id), patchStatus("paused")));
        long otherId = createGoal(OTHER_USER, "他人事件落库").id();
        inTx(() -> service.patch(OTHER_USER, String.valueOf(otherId), patchStatus("paused")));

        List<String> types = jdbc.queryForList(
                "SELECT DISTINCT event_type FROM agent_events WHERE user_id = ? AND goal_id = ?"
                        + " ORDER BY event_type",
                String.class, USER, id);
        List<String> expected = new ArrayList<>(List.of("goal_created", "goal_paused"));
        assertEquals(expected, types);
        assertTrue(GOAL_EVENT_TYPES.containsAll(types));

        // user_id 隔离：他人目标的事件归他人，当前用户查询不到
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE goal_id = ? AND user_id <> ?",
                Long.class, id, USER), "目标事件不得混入其它用户");
        assertEquals(2L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE user_id = ? AND goal_id = ?",
                Long.class, OTHER_USER, otherId));
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_events WHERE user_id = ? AND goal_id = ?",
                Long.class, OTHER_USER, id));

        // task_events 不再新增 task_id=0 行（也不再有 task:0 计数器行）
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id = 0", Long.class));
        assertEquals(0L, jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_event_streams WHERE stream_id = 'task:0'", Long.class));
    }
}