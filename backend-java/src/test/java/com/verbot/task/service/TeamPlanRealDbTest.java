package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.event.service.EventStore;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.context.junit.jupiter.SpringJUnitConfig;
import org.springframework.transaction.annotation.EnableTransactionManagement;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import javax.sql.DataSource;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * WB-14 验收（V-3/V-4，真实 MySQL 3307，可控事务）：团队确认在**一次事务**内
 * 建 2~4 子任务 + run + 收窄 mandate，快照写入父任务 {@code work_reports}；
 * 同一计划重放幂等（不重复建、replayed=true），不同计划 409；预算/子任务数/
 * 同 Agent 活跃子任务/顶层校验拒绝时零落库。
 *
 * <p>为什么不冒充真 E2E：本测试不调 Java HTTP、不调 Python/LLM（主控在 flag
 * 开启后执行真 E2E）；它只验证事务/幂等/拒绝矩阵这类纯 DB 行为。连不上 MySQL
 * 时以 JUnit Assumption 跳过（报告如实记「未实测」）。</p>
 */
@SpringJUnitConfig(TeamPlanRealDbTest.TeamDbConfig.class)
class TeamPlanRealDbTest {

    /** V2-A2：mandate 签发要求真实存在的绝对工作区。 */
    private static final String TEST_WORKSPACE = System.getProperty("java.io.tmpdir");

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    static {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    private final TeamPlanTxService teamPlanTxService;

    private final TaskMandateService mandateService;

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbc;

    private final TransactionTemplate tx;

    private final List<Long> createdTaskIds = new ArrayList<>();

    @Autowired
    TeamPlanRealDbTest(TeamPlanTxService teamPlanTxService,
                       TaskMandateService mandateService,
                       TaskMapper taskMapper,
                       JdbcTemplate jdbc,
                       DataSourceTransactionManager transactionManager) {
        this.teamPlanTxService = teamPlanTxService;
        this.mandateService = mandateService;
        this.taskMapper = taskMapper;
        this.jdbc = jdbc;
        this.tx = new TransactionTemplate(transactionManager);
    }

    @BeforeEach
    void requireDb() {
        RealDbTestSupport.assumeAvailable();
        assumeTrue(owner() != null, "测试库无可用 agent_configs");
    }

    @Test
    @DisplayName("V-3：一次事务建 3 子任务/run/mandate + 快照；agent_run_id=run_id")
    void confirm_createsThreeMembersAtomically() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        issueMandate(parentId, owner);
        List<Long> agentIds = userAgents(owner.userId());
        assumeTrue(!agentIds.isEmpty(), "dev 库该用户无可用 Agent");

        List<TeamPlanPreparedMember> prepared = List.of(
                prepared(owner, parentId, agentIds.get(0), "m1", 1000, List.of()),
                prepared(owner, parentId, agentIds.get(0), "m2", 2000, List.of("m1")),
                prepared(owner, parentId, agentIds.get(0), "m3", 3000, List.of("m1", "m2")));
        TeamPlanV1 plan = plan("m1", "m2", "m3");

        TeamPlanConfirmData data = teamPlanTxService.prepare(
                taskMapper.selectById(parentId), owner.userId(), prepared, "fp-create", plan);

        assertFalse(data.getReplayed());
        assertEquals(3, data.getMembers().size());
        assertEquals(3, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(3, count("SELECT COUNT(*) FROM task_mandates m JOIN tasks t ON t.id = m.task_id"
                + " WHERE t.parent_task_id = ?", parentId));
        assertEquals(3, count("SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                + " WHERE t.parent_task_id = ? AND r.state = 'pending'", parentId));
        // agent_run_id = task_runs.run_id
        for (TeamPlanConfirmData.MemberResult member : data.getMembers()) {
            String runId = jdbc.queryForObject(
                    "SELECT run_id FROM task_runs WHERE task_id = ?", String.class,
                    member.getTaskId());
            assertEquals(member.getAgentRunId(), runId);
            assertNotNull(member.getTaskId());
            assertNotNull(member.getAgentRunId());
        }
        // 快照（C-D11）：work_reports.status=team_plan，summary 带 fingerprint
        assertEquals(1, count("SELECT COUNT(*) FROM work_reports WHERE task_id = ?"
                + " AND status = 'team_plan'", parentId));
        String summary = jdbc.queryForObject(
                "SELECT summary FROM work_reports WHERE task_id = ?", String.class, parentId);
        assertEquals("team_plan_v1|fp-create", summary);
        String conclusions = jdbc.queryForObject(
                "SELECT conclusions FROM work_reports WHERE task_id = ?", String.class, parentId);
        assertTrue(conclusions.contains("fp-create"));
    }

    @Test
    @DisplayName("V-3：同一计划重放 → replayed=true，零新增")
    void replay_samePlanIsIdempotent() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        issueMandate(parentId, owner);
        List<Long> agentIds = userAgents(owner.userId());
        assumeTrue(!agentIds.isEmpty(), "dev 库该用户无可用 Agent");

        List<TeamPlanPreparedMember> prepared = List.of(
                prepared(owner, parentId, agentIds.get(0), "m1", 1000, List.of()),
                prepared(owner, parentId, agentIds.get(0), "m2", 2000, List.of("m1")));
        TeamPlanV1 plan = plan("m1", "m2");
        teamPlanTxService.prepare(taskMapper.selectById(parentId), owner.userId(),
                prepared, "fp-replay", plan);
        int children = count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId);

        TeamPlanConfirmData replay = teamPlanTxService.prepare(
                taskMapper.selectById(parentId), owner.userId(), prepared, "fp-replay", plan);

        assertTrue(replay.getReplayed());
        assertEquals(children, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(children, replay.getMembers().size());
    }

    @Test
    @DisplayName("V-3：已有方案且 fingerprint 不同 → 409 team_plan_exists，零新增")
    void replay_differentPlanConflicts() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        issueMandate(parentId, owner);
        List<Long> agentIds = userAgents(owner.userId());
        assumeTrue(!agentIds.isEmpty(), "dev 库该用户无可用 Agent");

        List<TeamPlanPreparedMember> prepared = List.of(
                prepared(owner, parentId, agentIds.get(0), "m1", 1000, List.of()),
                prepared(owner, parentId, agentIds.get(0), "m2", 2000, List.of("m1")));
        teamPlanTxService.prepare(taskMapper.selectById(parentId), owner.userId(),
                prepared, "fp-original", plan("m1", "m2"));
        int children = count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId);

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanTxService.prepare(taskMapper.selectById(parentId), owner.userId(),
                        prepared, "fp-changed", plan("m1", "m2")));
        assertEquals("team_plan_exists", ex.getReasonCode());
        assertEquals(409, ex.getHttpStatus());
        assertEquals(children, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
    }

    @Test
    @DisplayName("V-4：超预算 → budget_exhausted，零落库")
    void budgetExceeded_rollsBackAll() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, 1000);
        issueMandate(parentId, owner);
        List<Long> agentIds = userAgents(owner.userId());
        assumeTrue(!agentIds.isEmpty(), "dev 库该用户无可用 Agent");

        List<TeamPlanPreparedMember> prepared = List.of(
                prepared(owner, parentId, agentIds.get(0), "m1", 800, List.of()),
                prepared(owner, parentId, agentIds.get(0), "m2", 800, List.of()));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanTxService.prepare(taskMapper.selectById(parentId),
                        owner.userId(), prepared, "fp-budget", plan("m1", "m2")));
        assertEquals("budget_exhausted", ex.getReasonCode());
        assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(0, count("SELECT COUNT(*) FROM work_reports WHERE task_id = ?", parentId));
    }

    @Test
    @DisplayName("V-4：同 Agent 已有活跃子任务 → agent_busy，零新增")
    void agentBusy_rollsBackAll() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        issueMandate(parentId, owner);
        List<Long> agentIds = userAgents(owner.userId());
        assumeTrue(!agentIds.isEmpty(), "dev 库该用户无可用 Agent");
        insertChild(parentId, owner, agentIds.get(0), "created");

        List<TeamPlanPreparedMember> prepared = List.of(
                prepared(owner, parentId, agentIds.get(0), "m1", 1000, List.of()),
                prepared(owner, parentId, agentIds.get(0), "m2", 2000, List.of("m1")));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanTxService.prepare(taskMapper.selectById(parentId),
                        owner.userId(), prepared, "fp-busy", plan("m1", "m2")));
        assertEquals("agent_busy", ex.getReasonCode());
        assertEquals(1, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(0, count("SELECT COUNT(*) FROM work_reports WHERE task_id = ?", parentId));
    }

    @Test
    @DisplayName("V-4：父已有 3 子 + 本次 2 成员 → children_limit，零新增")
    void childrenLimit_rollsBackAll() {
        Owner owner = owner();
        long parentId = insertParent(owner, null, null);
        issueMandate(parentId, owner);
        List<Long> agentIds = userAgents(owner.userId());
        assumeTrue(!agentIds.isEmpty(), "dev 库该用户无可用 Agent");
        for (int i = 0; i < 3; i++) {
            insertChild(parentId, owner, agentIds.get(0), "done");
        }

        List<TeamPlanPreparedMember> prepared = List.of(
                prepared(owner, parentId, agentIds.get(0), "m1", 1000, List.of()),
                prepared(owner, parentId, agentIds.get(0), "m2", 2000, List.of("m1")));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanTxService.prepare(taskMapper.selectById(parentId),
                        owner.userId(), prepared, "fp-limit", plan("m1", "m2")));
        assertEquals("children_limit", ex.getReasonCode());
        assertEquals(3, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(0, count("SELECT COUNT(*) FROM work_reports WHERE task_id = ?", parentId));
    }

    @Test
    @DisplayName("V-4：非顶层任务 → parent_not_top_level")
    void childParentRejected() {
        Owner owner = owner();
        long grandParent = insertParent(owner, null, null);
        long parentId = insertParent(owner, grandParent, null);
        issueMandate(parentId, owner);

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanTxService.prepare(taskMapper.selectById(parentId),
                        owner.userId(), List.of(), "fp-child", plan("m1", "m2")));
        assertEquals("parent_not_top_level", ex.getReasonCode());
    }

    // ---------------------------------------------------------------------
    // 夹具
    // ---------------------------------------------------------------------

    private TeamPlanPreparedMember prepared(Owner owner, long parentId, long agentId, String key,
                                            int budget, List<String> dependsOn) {
        Task child = new Task();
        child.setUserId(owner.userId());
        child.setSessionId("wb14-team-session");
        child.setAgentId(agentId);
        child.setTitle("团队子任务 " + key);
        child.setInputText("成员 " + key + " 的任务");
        child.setInputType("text");
        child.setCommandMode("goal");
        child.setWorkspacePath(TEST_WORKSPACE);
        child.setTokenBudget(budget);
        child.setStatus("created");
        child.setRetryCount(0);
        child.setParentTaskId(parentId);
        child.setCreatedAt(LocalDateTime.now());
        child.setUpdatedAt(LocalDateTime.now());
        return new TeamPlanPreparedMember(child, List.of("file_read"), key,
                "角色-" + key, dependsOn, budget, false);
    }

    private static TeamPlanV1 plan(String... keys) {
        List<TeamPlanMember> members = new ArrayList<>();
        for (String key : keys) {
            TeamPlanMember member = new TeamPlanMember();
            member.setKey(key);
            member.setRole("角色-" + key);
            member.setAgentId(1L);
            member.setDescription("成员 " + key);
            member.setBudget(TeamPlanService.MIN_MEMBER_BUDGET);
            member.setIsolation("shared");
            members.add(member);
        }
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion("team_plan_v1");
        plan.setBrief("团队 brief");
        plan.setMembers(members);
        return plan;
    }

    private Owner owner() {
        List<Map<String, Object>> rows = jdbc.queryForList(
                "SELECT a.id AS agent_id, a.user_id FROM agent_configs a"
                        + " JOIN agent_skills s ON s.agent_id = a.id"
                        + " WHERE a.is_deleted = 0 GROUP BY a.id, a.user_id ORDER BY a.id LIMIT 1");
        if (rows.isEmpty()) {
            return null;
        }
        return new Owner(((Number) rows.get(0).get("user_id")).longValue(),
                ((Number) rows.get(0).get("agent_id")).longValue());
    }

    private List<Long> userAgents(long userId) {
        return jdbc.queryForList(
                "SELECT id FROM agent_configs WHERE user_id = ? AND is_deleted = 0 ORDER BY id",
                Long.class, userId);
    }

    private long insertParent(Owner owner, Long parentTaskId, Integer tokenBudget) {
        long id = uniqueId();
        Task task = baseTask(owner, "wb14-team-parent", id);
        task.setParentTaskId(parentTaskId);
        task.setTokenBudget(tokenBudget);
        taskMapper.insert(task);
        createdTaskIds.add(id);
        return id;
    }

    private void insertChild(long parentId, Owner owner, long agentId, String status) {
        long id = uniqueId();
        Task task = baseTask(owner, "wb14-team-prechild", id);
        task.setParentTaskId(parentId);
        task.setAgentId(agentId);
        task.setStatus(status);
        taskMapper.insert(task);
        createdTaskIds.add(id);
    }

    private void issueMandate(long taskId, Owner owner) {
        Task task = taskMapper.selectById(taskId);
        tx.executeWithoutResult(status -> mandateService.ensureIssued(
                task, List.of("file_read")));
    }

    private static Task baseTask(Owner owner, String title, long id) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(owner.userId());
        task.setAgentId(owner.agentId());
        task.setSessionId("wb14-team-" + id);
        task.setTitle(title);
        task.setInputText("x");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath(TEST_WORKSPACE);
        task.setStatus("created");
        task.setRetryCount(0);
        task.setPinned(0);
        task.setIsDeleted(0);
        task.setCreatedAt(LocalDateTime.now());
        task.setUpdatedAt(LocalDateTime.now());
        return task;
    }

    private int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private boolean dbReachable() {
        try {
            jdbc.queryForObject("SELECT 1", Integer.class);
            return true;
        } catch (RuntimeException ex) {
            return false;
        }
    }

    private static long uniqueId() {
        return 9_750_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_033L, 1_000_000_000L);
    }

    @org.junit.jupiter.api.AfterEach
    void cleanup() {
        List<Long> ids = new ArrayList<>(createdTaskIds);
        for (long parentId : createdTaskIds) {
            ids.addAll(jdbc.queryForList(
                    "SELECT id FROM tasks WHERE parent_task_id = ?", Long.class, parentId));
        }
        for (long taskId : ids) {
            jdbc.update("DELETE FROM work_reports WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM llm_usage WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        }
        createdTaskIds.clear();
    }

    // ---------------------------------------------------------------------
    // Spring 装配（真实 MySQL；@Transactional 由代理生效）
    // ---------------------------------------------------------------------

    @Configuration
    @EnableTransactionManagement(proxyTargetClass = true)
    static class TeamDbConfig {

        @Bean
        DataSource dataSource() {
            return RealDbTestSupport.dataSource();
        }

        @Bean
        JdbcTemplate jdbcTemplate(DataSource dataSource) {
            return new JdbcTemplate(dataSource);
        }

        @Bean
        DataSourceTransactionManager transactionManager(DataSource dataSource) {
            return new DataSourceTransactionManager(dataSource);
        }

        @Bean
        SqlSessionFactory sqlSessionFactory(DataSource dataSource) throws Exception {
            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(TaskRunMapper.class);
            configuration.addMapper(AgentSkillMapper.class);
            configuration.addMapper(SkillMapper.class);
            configuration.addMapper(AgentMapper.class);
            configuration.addMapper(ApiKeyMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            return factoryBean.getObject();
        }

        @Bean
        SqlSessionTemplate sqlSessionTemplate(SqlSessionFactory sqlSessionFactory) {
            return new SqlSessionTemplate(sqlSessionFactory);
        }

        @Bean
        TaskMapper taskMapper(SqlSessionTemplate template) {
            return template.getMapper(TaskMapper.class);
        }

        @Bean
        TaskRunMapper taskRunMapper(SqlSessionTemplate template) {
            return template.getMapper(TaskRunMapper.class);
        }

        @Bean
        AgentSkillMapper agentSkillMapper(SqlSessionTemplate template) {
            return template.getMapper(AgentSkillMapper.class);
        }

        @Bean
        SkillMapper skillMapper(SqlSessionTemplate template) {
            return template.getMapper(SkillMapper.class);
        }

        @Bean
        AgentMapper agentMapper(SqlSessionTemplate template) {
            return template.getMapper(AgentMapper.class);
        }

        @Bean
        ApiKeyMapper apiKeyMapper(SqlSessionTemplate template) {
            return template.getMapper(ApiKeyMapper.class);
        }

        @Bean
        TaskDispatchLimiter taskDispatchLimiter(JdbcTemplate jdbcTemplate) {
            return new TaskDispatchLimiter(jdbcTemplate, 12, 3);
        }

        @Bean
        TaskRunService taskRunService(TaskRunMapper taskRunMapper, JdbcTemplate jdbcTemplate,
                                      TaskDispatchLimiter taskDispatchLimiter) {
            return new TaskRunService(taskRunMapper, jdbcTemplate, taskDispatchLimiter,
                    new EventStore(jdbcTemplate));
        }

        @Bean
        TaskMandateService taskMandateService(JdbcTemplate jdbcTemplate,
                                              AgentSkillMapper agentSkillMapper,
                                              SkillMapper skillMapper) {
            return new TaskMandateService(jdbcTemplate, agentSkillMapper, skillMapper,
                    new ObjectMapper(), new EventStore(jdbcTemplate));
        }

        @Bean
        TeamPlanTxService teamPlanTxService(TaskMapper taskMapper, TaskRunService taskRunService,
                                            TaskMandateService taskMandateService,
                                            JdbcTemplate jdbcTemplate) {
            return new TeamPlanTxService(taskMapper, taskRunService, taskMandateService,
                    jdbcTemplate, new ObjectMapper());
        }

        private static String env(String key, String fallback) {
            String value = System.getenv(key);
            return (value == null || value.isBlank()) ? fallback : value;
        }
    }

    private record Owner(long userId, long agentId) {
    }
}