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
import com.verbot.task.dto.response.TeamReassignData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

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
 * WB-17 验收（V-3/V-5，真实 MySQL 3307，可控事务）：改派在**一次事务**内创建
 * 新子任务 + run + 收窄 mandate（origin_ref 引用被替换 run），旧 run/任务保留；
 * 同一请求重放不重复建；不同请求 409；预算超限/成员 done/旧 run 运行中明确拒绝且零落库。
 *
 * <p>为什么不冒充真 E2E：本测试不调 Java HTTP、不调 Python/LLM（主控在团队 flag 开启后
 * 执行真 E2E）；只验证事务/幂等/拒绝矩阵这类纯 DB 行为。连不上 MySQL 时以 JUnit
 * Assumption 跳过（报告如实记「未实测」）。</p>
 */
@SpringJUnitConfig(TeamReassignRealDbTest.TeamReassignDbConfig.class)
class TeamReassignRealDbTest {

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

    private final TeamReassignTxService reassignTxService;

    private final TaskMandateService mandateService;

    private final TaskRunService taskRunService;

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbc;

    private final TransactionTemplate tx;

    private final List<Long> createdTaskIds = new ArrayList<>();

    @Autowired
    TeamReassignRealDbTest(TeamReassignTxService reassignTxService,
                           TaskMandateService mandateService,
                           TaskRunService taskRunService,
                           TaskMapper taskMapper,
                           JdbcTemplate jdbc,
                           DataSourceTransactionManager transactionManager) {
        this.reassignTxService = reassignTxService;
        this.mandateService = mandateService;
        this.taskRunService = taskRunService;
        this.taskMapper = taskMapper;
        this.jdbc = jdbc;
        this.tx = new TransactionTemplate(transactionManager);
    }

    @BeforeEach
    void requireDb() {
        assumeTrue(dbReachable(), "MySQL 不可用，未实测");
        assumeTrue(owner() != null, "dev 库无可用 agent_configs");
    }

    @Test
    @DisplayName("V-3：一次事务建新子任务/run/mandate；旧 run/任务保留；同请求重放幂等")
    void reassign_createsChildAtomically_andReplayIsIdempotent() {
        Owner owner = owner();
        long parentId = insertParent(owner, 10000);
        issueMandate(parentId, owner, List.of("file_read"));
        long childId = insertChild(owner, parentId, owner.agentId(), "error");
        String oldRunId = startAndEnd(childId);

        TeamReassignPrepared prepared = prepared(owner, parentId, childId, oldRunId,
                1000, "fp-reassign-1");
        TeamReassignData data = reassignTxService.prepare(prepared);

        assertFalse(data.getReplayed());
        assertEquals(parentId, data.getParentTaskId());
        assertEquals(childId, data.getReplacedTaskId());
        assertEquals(oldRunId, data.getReplacedRunId());
        assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));

        Task newChild = taskMapper.selectById(data.getNewTaskId());
        assertNotNull(newChild);
        assertEquals(parentId, newChild.getParentTaskId());
        assertEquals("created", newChild.getStatus());
        assertEquals(1000, newChild.getTokenBudget());
        assertEquals("改派新成员输入", newChild.getInputText());
        assertEquals(1, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ? AND run_id = ?"
                + " AND state = 'pending'", data.getNewTaskId(), data.getNewAgentRunId()));
        assertEquals(1, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?"
                + " AND origin = 'user' AND origin_ref LIKE ?",
                data.getNewTaskId(), "reassign:" + oldRunId + ":" + data.getNewAgentRunId() + ":%"));
        String tools = jdbc.queryForObject(
                "SELECT JSON_EXTRACT(scope_json, '$.allowed_tools') FROM task_mandates"
                        + " WHERE task_id = ?", String.class, data.getNewTaskId());
        assertTrue(tools.contains("file_read"));
        // 旧 run/任务保留
        assertEquals("ended", jdbc.queryForObject(
                "SELECT state FROM task_runs WHERE run_id = ?", String.class, oldRunId));
        assertEquals("error", jdbc.queryForObject(
                "SELECT status FROM tasks WHERE id = ?", String.class, childId));

        TeamReassignData replay = reassignTxService.prepare(prepared);
        assertTrue(replay.getReplayed());
        assertEquals(data.getNewTaskId(), replay.getNewTaskId());
        assertEquals(data.getNewAgentRunId(), replay.getNewAgentRunId());
        assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));

        TeamPlanRejectedException conflict = assertThrows(TeamPlanRejectedException.class,
                () -> reassignTxService.prepare(prepared(owner, parentId, childId, oldRunId,
                        1000, "fp-reassign-changed")));
        assertEquals("reassign_conflict", conflict.getReasonCode());
        assertEquals(409, conflict.getHttpStatus());
        assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
    }

    @Test
    @DisplayName("V-3：预算超父剩余 → budget_exhausted，零新增（旧预算不回收）")
    void budgetExceeded_rollsBack() {
        Owner owner = owner();
        long parentId = insertParent(owner, 1000);
        issueMandate(parentId, owner, List.of("file_read"));
        long childId = insertChild(owner, parentId, owner.agentId(), "error");
        String oldRunId = startAndEnd(childId);

        TeamReassignPrepared prepared = prepared(owner, parentId, childId, oldRunId,
                500, "fp-budget");
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> reassignTxService.prepare(prepared));
        assertEquals("budget_exhausted", ex.getReasonCode());
        assertEquals(1, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals(0, count("SELECT COUNT(*) FROM task_mandates m JOIN tasks t ON t.id = m.task_id"
                + " WHERE t.parent_task_id = ? AND m.origin_ref LIKE 'reassign:%'", parentId));
    }

    @Test
    @DisplayName("V-3：旧 run 运行中 → member_run_active；不自动停止/重试，零新增")
    void activeRunRejected() {
        Owner owner = owner();
        long parentId = insertParent(owner, 10000);
        issueMandate(parentId, owner, List.of("file_read"));
        long childId = insertChild(owner, parentId, owner.agentId(), "executing");
        Task child = taskMapper.selectById(childId);
        String runId = taskRunService.startRun(child).getRunId();

        TeamReassignPrepared prepared = prepared(owner, parentId, childId, runId,
                1000, "fp-active");
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> reassignTxService.prepare(prepared));
        assertEquals("member_run_active", ex.getReasonCode());
        assertEquals(1, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
        assertEquals("pending", jdbc.queryForObject(
                "SELECT state FROM task_runs WHERE run_id = ?", String.class, runId));
    }

    @Test
    @DisplayName("V-3：被替换成员 done → member_state_invalid，零新增")
    void doneMemberRejected() {
        Owner owner = owner();
        long parentId = insertParent(owner, 10000);
        issueMandate(parentId, owner, List.of("file_read"));
        long childId = insertChild(owner, parentId, owner.agentId(), "done");
        String oldRunId = startAndEnd(childId);

        TeamReassignPrepared prepared = prepared(owner, parentId, childId, oldRunId,
                1000, "fp-done");
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> reassignTxService.prepare(prepared));
        assertEquals("member_state_invalid", ex.getReasonCode());
        assertEquals(1, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
    }

    // ---------------------------------------------------------------------
    // 夹具
    // ---------------------------------------------------------------------

    private TeamReassignPrepared prepared(Owner owner, long parentId, long childId,
                                          String oldRunId, int budget, String fingerprint) {
        return new TeamReassignPrepared(owner.userId(), taskMapper.selectById(parentId),
                taskMapper.selectById(childId), oldRunId, owner.agentId(),
                "改派新成员输入", budget, true, List.of("file_read"), "workspace_write",
                fingerprint);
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

    private long insertParent(Owner owner, Integer tokenBudget) {
        long id = uniqueId();
        Task task = baseTask(owner, "wb17-team-parent", id);
        task.setTokenBudget(tokenBudget);
        taskMapper.insert(task);
        createdTaskIds.add(id);
        return id;
    }

    private long insertChild(Owner owner, long parentId, long agentId, String status) {
        long id = uniqueId();
        Task task = baseTask(owner, "wb17-team-child", id);
        task.setParentTaskId(parentId);
        task.setAgentId(agentId);
        task.setTokenBudget(800);
        task.setStatus(status);
        taskMapper.insert(task);
        createdTaskIds.add(id);
        return id;
    }

    /** 建 pending run 并收口为 ended/error（模拟失败成员，避免依赖 Python）。 */
    private String startAndEnd(long taskId) {
        Task task = taskMapper.selectById(taskId);
        String runId = taskRunService.startRun(task).getRunId();
        taskRunService.markEnded(runId, "error", "error", "wb17 fixture");
        return runId;
    }

    private void issueMandate(long taskId, Owner owner, List<String> tools) {
        Task task = taskMapper.selectById(taskId);
        tx.executeWithoutResult(status -> mandateService.ensureIssued(task, tools));
    }

    private static Task baseTask(Owner owner, String title, long id) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(owner.userId());
        task.setAgentId(owner.agentId());
        task.setSessionId("wb17-team-" + id);
        task.setTitle(title);
        task.setInputText("x");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp");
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
        return 9_760_000_000L + Math.floorMod(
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

    /** 测试用户/Agent（dev 库）。 */
    private record Owner(long userId, long agentId) {
    }

    // ---------------------------------------------------------------------
    // Spring 装配（真实 MySQL；@Transactional 由代理生效）
    // ---------------------------------------------------------------------

    @Configuration
    @EnableTransactionManagement(proxyTargetClass = true)
    static class TeamReassignDbConfig {

        @Bean
        DataSource dataSource() {
            String url = "jdbc:mysql://" + env("MYSQL_HOST", "localhost") + ":"
                    + env("MYSQL_PORT", "3307") + "/verbot"
                    + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                    + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
            DriverManagerDataSource ds = new DriverManagerDataSource(
                    url, env("MYSQL_USERNAME", "root"), env("MYSQL_PASSWORD", "verbot123"));
            ds.setDriverClassName("com.mysql.cj.jdbc.Driver");
            return ds;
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
        TeamReassignTxService teamReassignTxService(TaskMapper taskMapper,
                                                    TaskRunService taskRunService,
                                                    TaskMandateService taskMandateService,
                                                    JdbcTemplate jdbcTemplate) {
            return new TeamReassignTxService(taskMapper, taskRunService, taskMandateService,
                    jdbcTemplate);
        }

        private static String env(String key, String fallback) {
            String value = System.getenv(key);
            return value == null || value.isBlank() ? fallback : value;
        }
    }
}