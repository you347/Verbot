package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.aop.support.AopUtils;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.context.junit.jupiter.SpringJUnitConfig;
import org.springframework.transaction.annotation.EnableTransactionManagement;

import tools.jackson.databind.ObjectMapper;

import javax.sql.DataSource;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/B1 V2：{@code prepareSupervise} 的 {@code @Transactional} 在真实 Spring 代理下生效。
 *
 * <p>与 {@link TaskSuperviseSlotTest} 的区别：那里用手工 {@code TransactionTemplate}
 * 等价验证 SQL 原子性，本类启动真实 Spring 容器（{@code @SpringJUnitConfig} +
 * {@code @EnableTransactionManagement}），断言注入的是代理对象，且事务中途失败时
 * 父 run / 子任务 / 事件 / Mandate 整体回滚。数据层为真实 MySQL 3307，不 mock。</p>
 */
@SpringJUnitConfig(TaskSuperviseTxProxyTest.TxConfig.class)
class TaskSuperviseTxProxyTest {

    private static final AtomicInteger TASK_ID_SEQ = new AtomicInteger();

    static {
        // lambda 列名解析依赖 TableInfo，必须在 Spring 上下文装配前完成
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);
    }

    private final TaskWriteTxService writeTx;
    private final TaskDispatchLimiter limiter;
    private final JdbcTemplate jdbc;

    @org.springframework.beans.factory.annotation.Autowired
    TaskSuperviseTxProxyTest(TaskWriteTxService writeTx,
                             TaskDispatchLimiter limiter,
                             JdbcTemplate jdbc) {
        this.writeTx = writeTx;
        this.limiter = limiter;
        this.jdbc = jdbc;
    }

    @Test
    @DisplayName("Spring 代理：prepareSupervise 中途失败整体回滚并归还新占槽")
    void proxiedPrepareSupervise_midFailure_rollsBackAndReleasesSlot() {
        assumeTrue(dbReachable(), "MySQL 不可用，未实测");
        assertTrue(AopUtils.isAopProxy(writeTx),
                "注入的 TaskWriteTxService 必须是代理，否则 @Transactional 不生效");

        long parentId = uniqueTaskId();
        long probeId = parentId + 1;
        try {
            Owner owner = insertTask(parentId);
            // 子任务 id 与父任务相同 → 主键冲突，制造「父 run 已插入」后的中途失败
            Task badChild = childTask(owner, parentId);
            badChild.setId(parentId);

            assertThrows(RuntimeException.class, () -> writeTx.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(), List.of(badChild)));

            assertEquals("created", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events WHERE task_id = ?", parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", parentId));
            assertFalse(limiter.isHeld(parentId), "失败后应归还本次新占的槽");
            assertTrue(limiter.tryAcquire(probeId, owner.userId()), "槽位应已可再次申请");
        } finally {
            limiter.release(parentId);
            limiter.release(probeId);
            cleanup(parentId);
        }
    }

    // ---------------------- Spring 装配 ----------------------

    @Configuration
    @EnableTransactionManagement(proxyTargetClass = true)
    static class TxConfig {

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
        TaskDispatchLimiter taskDispatchLimiter(JdbcTemplate jdbcTemplate) {
            return new TaskDispatchLimiter(jdbcTemplate, 1, 1);
        }

        @Bean
        TaskRunService taskRunService(TaskRunMapper taskRunMapper,
                                      JdbcTemplate jdbcTemplate,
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
        TaskWriteTxService taskWriteTxService(TaskMapper taskMapper,
                                              TaskRunService taskRunService,
                                              TaskMandateService taskMandateService,
                                              TaskDispatchLimiter taskDispatchLimiter,
                                              JdbcTemplate jdbcTemplate) {
            return new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                    taskDispatchLimiter, jdbcTemplate);
        }

        private static String env(String key, String fallback) {
            String value = System.getenv(key);
            return (value == null || value.isBlank()) ? fallback : value;
        }
    }

    // ---------------------- 夹具 ----------------------

    private record Owner(long userId, long agentId) {
    }

    private boolean dbReachable() {
        try {
            jdbc.queryForObject("SELECT 1", Integer.class);
            return true;
        } catch (RuntimeException ex) {
            return false;
        }
    }

    private Owner insertTask(long taskId) {
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, 'b1-tx-proxy-test', 'x', 'text', 'goal', '/tmp', 'created')",
                taskId, "b1-tx-" + taskId, userId, agentId);
        return new Owner(userId, agentId);
    }

    private static Task parentTask(long id, Owner owner) {
        Task task = baseTask(owner);
        task.setId(id);
        task.setTitle("b1-tx-parent");
        return task;
    }

    private static Task childTask(Owner owner, long parentId) {
        Task task = baseTask(owner);
        task.setTitle("b1-tx-child");
        task.setParentTaskId(parentId);
        return task;
    }

    private static Task baseTask(Owner owner) {
        Task task = new Task();
        task.setUserId(owner.userId());
        task.setAgentId(owner.agentId());
        task.setSessionId("b1-tx-session");
        task.setInputText("帮我做一个演示");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp");
        task.setStatus("created");
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private void cleanup(long parentId) {
        for (Long childId : jdbc.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id = ?", Long.class, parentId)) {
            deleteTask(childId);
        }
        deleteTask(parentId);
    }

    private void deleteTask(long taskId) {
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static long uniqueTaskId() {
        // 与其它 realDb 测试错开号段，并叠加序号避免同毫秒撞 id
        return 9_600_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }
}