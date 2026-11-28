package com.verbot.autonomy.policy.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.dto.AutonomyPolicyPutRequest;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.entity.AgentPolicy;
import com.verbot.autonomy.policy.mapper.AgentPolicyMapper;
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
 * Autonomy 用户策略 RealDb 测试（K-J2）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖 Gate：未配置默认策略 / PUT 新建与整体替换 / 乐观锁 / user scope 单行
 * （含历史 NULL 重复行清理）/ DND/预算/工具 JSON 校验 / 跨用户隔离。</p>
 *
 * <p>隔离：只连 {@code verbot_test}；每个用例前清空测试用户的 {@code agent_policies}，
 * 不触碰基线用户/其它业务行。</p>
 */
class AutonomyPolicyRealDbTest {

    private static final long USER = RealDbTestSupport.BASELINE_USER_ID;

    private static final long OTHER_USER = RealDbTestSupport.OTHER_USER_ID;

    private static JdbcTemplate jdbc;

    private static AgentPolicyMapper mapper;

    private static AutonomyPolicyService service;

    private static AutonomyProperties properties;

    private static TransactionTemplate tx;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, AgentPolicy.class);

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
            configuration.addMapper(AgentPolicyMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(AgentPolicyMapper.class);
            jdbc = jdbcTemplate;

            properties = new AutonomyProperties();
            service = new AutonomyPolicyService(mapper, properties, new ObjectMapper());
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
            jdbc.update("DELETE FROM agent_policies WHERE user_id IN (?, ?)", USER, OTHER_USER);
        }
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        jdbc.update("DELETE FROM agent_policies WHERE user_id IN (?, ?)", USER, OTHER_USER);
        properties.getDnd().setStart("22:00");
        properties.getDnd().setEnd("08:00");
    }

    // ==================================================================
    // 默认值 / 新建
    // ==================================================================

    @Test
    @DisplayName("GET：未配置返回默认策略（id=null、version=0、L2、enabled=true、DND 22:00–08:00）")
    void getReturnsDefaultsWhenAbsent() {
        AutonomyPolicyView view = service.get(USER);
        assertNull(view.id());
        assertEquals("user", view.scopeType());
        assertNull(view.scopeId());
        assertEquals("L2", view.autonomyLevel());
        assertNull(view.allowedToolsJson());
        assertNull(view.budgetJson());
        assertEquals(Map.of("start", "22:00", "end", "08:00"), view.dndJson());
        assertTrue(view.enabled());
        assertEquals(0, view.version());
        assertNull(view.createdAt());
        assertNull(view.updatedAt());
        assertEquals(0, countRows(USER), "默认策略不落库");
    }

    @Test
    @DisplayName("PUT：不存在则创建单行（version=1、scope_id=NULL）；缺省字段回填默认")
    void putCreatesUserScopeRow() {
        AutonomyPolicyPutRequest request = new AutonomyPolicyPutRequest();
        request.setAutonomyLevel("l3");
        request.setAllowedToolsJson(Map.of("allow", List.of("file_read", "web_search")));
        request.setBudgetJson(Map.of("tokens", 1000, "minutes", 30.5));
        request.setDndJson(Map.of("start", "21:30", "max_per_hour", 3));
        request.setEnabled(false);

        AutonomyPolicyView created = inTx(() -> service.put(USER, request));
        assertNotNull(created.id());
        assertEquals("user", created.scopeType());
        assertNull(created.scopeId());
        assertEquals("L3", created.autonomyLevel());
        assertEquals(List.of("file_read", "web_search"),
                created.allowedToolsJson().get("allow"));
        assertEquals(1000, created.budgetJson().get("tokens"));
        assertEquals("21:30", created.dndJson().get("start"), "显式值保留");
        assertEquals("08:00", created.dndJson().get("end"), "缺省 end 用配置默认值补齐");
        assertEquals(3, created.dndJson().get("max_per_hour"));
        assertFalse(created.enabled());
        assertEquals(1, created.version());
        assertNotNull(created.createdAt());
        assertNotNull(created.updatedAt());
        assertEquals(1, countRows(USER));

        AgentPolicy row = mapper.selectUserScope(USER);
        assertNull(row.getScopeId());
        assertEquals("user", row.getScopeType());

        // 缺省 autonomy_level → L2，enabled 缺省 → true
        AutonomyPolicyPutRequest minimal = new AutonomyPolicyPutRequest();
        AutonomyPolicyView replaced = inTx(() -> service.put(USER, minimal));
        assertEquals(2, replaced.version());
        assertEquals("L2", replaced.autonomyLevel());
        assertTrue(replaced.enabled());
        assertNull(replaced.allowedToolsJson(), "整体替换：缺省 JSON 列清空");
        assertNull(replaced.budgetJson());
        assertEquals(Map.of("start", "22:00", "end", "08:00"), replaced.dndJson());
        assertEquals(1, countRows(USER));
    }

    // ==================================================================
    // 乐观锁 / 单行
    // ==================================================================

    @Test
    @DisplayName("乐观锁：version 不一致 409；version=0/缺省不校验；不存在时带 version 也 409")
    void versionConflict() {
        AutonomyPolicyPutRequest create = new AutonomyPolicyPutRequest();
        create.setAutonomyLevel("L1");
        assertEquals(1, inTx(() -> service.put(USER, create)).version());

        AutonomyPolicyPutRequest stale = new AutonomyPolicyPutRequest();
        stale.setAutonomyLevel("L3");
        stale.setVersion(99);
        AutonomyPolicyException conflict = assertThrows(AutonomyPolicyException.class,
                () -> inTx(() -> service.put(USER, stale)));
        assertEquals("AUTONOMY_VERSION_CONFLICT", conflict.getReasonCode());
        assertEquals(HttpStatus.CONFLICT, conflict.getStatus());
        assertEquals("L1", service.get(USER).autonomyLevel(), "冲突不落库");

        AutonomyPolicyPutRequest fresh = new AutonomyPolicyPutRequest();
        fresh.setAutonomyLevel("L3");
        fresh.setVersion(1);
        assertEquals(2, inTx(() -> service.put(USER, fresh)).version());

        AutonomyPolicyPutRequest noVersion = new AutonomyPolicyPutRequest();
        noVersion.setEnabled(false);
        assertEquals(3, inTx(() -> service.put(USER, noVersion)).version());
        assertEquals("L2", service.get(USER).autonomyLevel(), "缺省 level 回填 L2");

        jdbc.update("DELETE FROM agent_policies WHERE user_id = ?", USER);
        AutonomyPolicyPutRequest missingWithVersion = new AutonomyPolicyPutRequest();
        missingWithVersion.setVersion(5);
        assertEquals("AUTONOMY_VERSION_CONFLICT",
                assertThrows(AutonomyPolicyException.class,
                        () -> inTx(() -> service.put(USER, missingWithVersion))).getReasonCode());
        assertEquals(0, countRows(USER));
    }

    @Test
    @DisplayName("单行保证：历史 NULL scope 重复行由服务层清理，只保留最小 id 并更新")
    void duplicateUserScopeRowsAreCollapsed() {
        // MySQL 唯一键对 NULL 不判重（K-C 实测）：直接造两条 user scope 行
        jdbc.update("INSERT INTO agent_policies (user_id, scope_type, scope_id, autonomy_level,"
                + " enabled, version) VALUES (?, 'user', NULL, 'L1', 1, 1)", USER);
        jdbc.update("INSERT INTO agent_policies (user_id, scope_type, scope_id, autonomy_level,"
                + " enabled, version) VALUES (?, 'user', NULL, 'L3', 1, 5)", USER);
        assertEquals(2, countRows(USER));
        Long keepId = jdbc.queryForObject(
                "SELECT MIN(id) FROM agent_policies WHERE user_id = ?", Long.class, USER);

        AutonomyPolicyPutRequest request = new AutonomyPolicyPutRequest();
        request.setAutonomyLevel("L0");
        AutonomyPolicyView updated = inTx(() -> service.put(USER, request));

        assertEquals(1, countRows(USER), "重复 user scope 行被清理为单行");
        assertEquals(keepId, updated.id());
        assertEquals("L0", updated.autonomyLevel());
        assertEquals(2, updated.version());
    }

    // ==================================================================
    // JSON 校验
    // ==================================================================

    @Test
    @DisplayName("JSON 校验：DND HH:mm/正整数、预算非负数值、工具字符串数组；非法 400 且不落库")
    void jsonValidation() {
        assertBadRequest(requestWithDnd(Map.of("start", "25:00")), "start 非法");
        assertBadRequest(requestWithDnd(Map.of("end", "8:00")), "end 格式非法");
        assertBadRequest(requestWithDnd(Map.of("max_per_hour", 0)), "限流必须正整数");
        assertBadRequest(requestWithDnd(Map.of("max_per_day", 1.5)), "限流必须整数");

        AutonomyPolicyPutRequest badBudget = new AutonomyPolicyPutRequest();
        badBudget.setBudgetJson(Map.of("tokens", -1));
        assertBadRequest(badBudget, "预算负数");

        AutonomyPolicyPutRequest stringBudget = new AutonomyPolicyPutRequest();
        stringBudget.setBudgetJson(Map.of("tokens", "1000"));
        assertBadRequest(stringBudget, "预算非数值");

        AutonomyPolicyPutRequest badTools = new AutonomyPolicyPutRequest();
        badTools.setAllowedToolsJson(Map.of("allow", List.of("ok", 1)));
        assertBadRequest(badTools, "工具数组含非字符串");

        AutonomyPolicyPutRequest scalarTools = new AutonomyPolicyPutRequest();
        scalarTools.setAllowedToolsJson(Map.of("tools", "file_read"));
        assertBadRequest(scalarTools, "工具不是数组");

        // 非法 level / version
        AutonomyPolicyPutRequest badLevel = new AutonomyPolicyPutRequest();
        badLevel.setAutonomyLevel("L9");
        assertBadRequest(badLevel, "level 非法");
        AutonomyPolicyPutRequest badVersion = new AutonomyPolicyPutRequest();
        badVersion.setVersion(-1);
        assertBadRequest(badVersion, "version 非法");

        assertEquals(0, countRows(USER), "所有非法请求均不落库");

        // 合法扩展键允许（additionalProperties 契约）
        AutonomyPolicyPutRequest extended = new AutonomyPolicyPutRequest();
        extended.setDndJson(Map.of("start", "23:00", "end", "07:30", "custom_note", "ok"));
        extended.setBudgetJson(Map.of("tokens", 100, "custom_cost", 1.5));
        AutonomyPolicyView stored = inTx(() -> service.put(USER, extended));
        assertEquals("ok", stored.dndJson().get("custom_note"));
        assertEquals(1.5, stored.budgetJson().get("custom_cost"));
    }

    // ==================================================================
    // 跨用户
    // ==================================================================

    @Test
    @DisplayName("跨用户隔离：各用户各自 user scope 单行，互不可见")
    void crossUserIsolation() {
        AutonomyPolicyPutRequest request = new AutonomyPolicyPutRequest();
        request.setAutonomyLevel("L3");
        request.setEnabled(false);
        inTx(() -> service.put(USER, request));

        AutonomyPolicyView otherDefault = service.get(OTHER_USER);
        assertNull(otherDefault.id());
        assertEquals("L2", otherDefault.autonomyLevel());

        AutonomyPolicyPutRequest otherRequest = new AutonomyPolicyPutRequest();
        otherRequest.setAutonomyLevel("L1");
        AutonomyPolicyView other = inTx(() -> service.put(OTHER_USER, otherRequest));
        assertEquals(1, other.version());
        assertEquals("L1", other.autonomyLevel());
        assertEquals(1, countRows(USER));
        assertEquals(1, countRows(OTHER_USER));
        assertEquals("L3", service.get(USER).autonomyLevel());
    }

    // ==================================================================
    // 辅助
    // ==================================================================

    private static <T> T inTx(Supplier<T> action) {
        return tx.execute(status -> action.get());
    }

    private static AutonomyPolicyPutRequest requestWithDnd(Map<String, Object> dnd) {
        AutonomyPolicyPutRequest request = new AutonomyPolicyPutRequest();
        request.setDndJson(dnd);
        return request;
    }

    private static void assertBadRequest(AutonomyPolicyPutRequest request, String hint) {
        AutonomyPolicyException exception = assertThrows(AutonomyPolicyException.class,
                () -> inTx(() -> service.put(USER, request)), hint);
        assertEquals(HttpStatus.BAD_REQUEST, exception.getStatus(), hint);
        assertEquals(40001, exception.getCode(), hint);
    }

    private static long countRows(long userId) {
        Long count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM agent_policies WHERE user_id = ?", Long.class, userId);
        return count == null ? 0L : count;
    }
}