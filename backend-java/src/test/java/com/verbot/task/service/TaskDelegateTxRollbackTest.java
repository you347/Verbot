package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.event.service.EventStore;
import com.verbot.task.dto.request.InternalDelegateRequest;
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
import org.springframework.beans.factory.annotation.Autowired;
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
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * WB-8：{@code TaskWriteTxService.prepareDelegate} 在真实 Spring 事务代理下「中途失败整体回滚」。
 *
 * <p>夹具让子任务行插入成功、收窄 Mandate 签发失败（TaskMandateService 用 mock 抛错），
 * 断言 child task / child run / task_events / task_mandates 全部回滚，父任务行原样保留。
 * 数据层为真实 MySQL 3307；连不上时按 Assumption 跳过。</p>
 */
@SpringJUnitConfig(TaskDelegateTxRollbackTest.RollbackDbConfig.class)
class TaskDelegateTxRollbackTest {

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    static {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
        TableInfoHelper.initTableInfo(assistant, ApiKey.class);
    }

    private final TaskDelegateService delegateService;

    private final TaskWriteTxService writeTx;

    private final TaskMapper taskMapper;

    private final JdbcTemplate jdbc;

    @Autowired
    TaskDelegateTxRollbackTest(TaskDelegateService delegateService,
                               TaskWriteTxService writeTx,
                               TaskMapper taskMapper,
                               JdbcTemplate jdbc) {
        this.delegateService = delegateService;
        this.writeTx = writeTx;
        this.taskMapper = taskMapper;
        this.jdbc = jdbc;
    }

    @Test
    @DisplayName("Mandate 签发失败 → child task/run/events 整体回滚（父行不变）")
    void mandateFailure_rollsBackChildTaskAndRun() {
        assumeTrue(dbReachable(), "MySQL 不可用，未实测");
        assertTrue(AopUtils.isAopProxy(writeTx), "TaskWriteTxService 必须是代理，否则事务不生效");

        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs WHERE is_deleted = 0 ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();

        long parentId = uniqueId();
        try {
            Task parent = parentRow(userId, agentId, parentId);
            taskMapper.insert(parent);

            InternalDelegateRequest request = new InternalDelegateRequest();
            request.setAgentId(agentId);
            request.setDescription("回滚验证");

            assertThrows(RuntimeException.class, () -> delegateService.delegate(parentId, request));

            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId),
                    "子任务行必须回滚");
            assertEquals(0, count(
                    "SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                            + " WHERE t.parent_task_id = ?", parentId), "子 run 必须回滚");
            assertEquals(0, count(
                    "SELECT COUNT(*) FROM task_mandates m JOIN tasks t ON t.id = m.task_id"
                            + " WHERE t.parent_task_id = ?", parentId), "子 Mandate 必须回滚");
            assertEquals(0, count(
                    "SELECT COUNT(*) FROM task_events e JOIN tasks t ON t.id = e.task_id"
                            + " WHERE t.parent_task_id = ?", parentId), "子任务事件必须回滚");
            assertEquals("created", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, parentId),
                    "父任务不得被改写");
        } finally {
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", parentId);
            jdbc.update("DELETE FROM task_runs WHERE task_id = ?", parentId);
            jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", parentId);
            jdbc.update("DELETE FROM tasks WHERE id = ?", parentId);
        }
    }

    private static Task parentRow(long userId, long agentId, long id) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setSessionId("wb8-rollback-" + id);
        task.setTitle("wb8-rollback-parent");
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
        return 9_800_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_003L, 1_000_000_000L);
    }

    // ---------------------------------------------------------------------
    // Spring 装配（TaskMandateService 用 mock：issueScoped 抛错）
    // ---------------------------------------------------------------------

    @Configuration
    @EnableTransactionManagement(proxyTargetClass = true)
    static class RollbackDbConfig {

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
        TaskMandateService taskMandateService() {
            TaskMandateService mock = mock(TaskMandateService.class);
            when(mock.findByTaskId(anyLong())).thenReturn(new TaskMandateService.Mandate(
                    1L, Map.of("workspace_path", "/tmp",
                    "allowed_tools", List.of("file_read"),
                    "write_outputs", true), "pv-wb8", null));
            when(mock.loadBoundToolCodes(any())).thenReturn(List.of("file_read"));
            doThrow(new IllegalStateException("wb8 mandate insert failed"))
                    .when(mock).issueScoped(any(), any());
            return mock;
        }

        @Bean
        TaskWriteTxService taskWriteTxService(TaskMapper taskMapper, TaskRunService taskRunService,
                                              TaskMandateService taskMandateService,
                                              TaskDispatchLimiter taskDispatchLimiter,
                                              JdbcTemplate jdbcTemplate) {
            return new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                    taskDispatchLimiter, jdbcTemplate);
        }

        @Bean
        AgentConfigAssembler agentConfigAssembler(AgentSkillMapper agentSkillMapper,
                                                  SkillMapper skillMapper) {
            return new AgentConfigAssembler(agentSkillMapper, skillMapper);
        }

        @Bean
        TaskDelegateService taskDelegateService(TaskMapper taskMapper, AgentMapper agentMapper,
                                                ApiKeyMapper apiKeyMapper,
                                                TaskMandateService taskMandateService,
                                                TaskWriteTxService taskWriteTxService,
                                                AgentConfigAssembler agentConfigAssembler,
                                                JdbcTemplate jdbcTemplate) {
            return new TaskDelegateService(taskMapper, agentMapper, apiKeyMapper,
                    taskMandateService, taskWriteTxService, agentConfigAssembler, jdbcTemplate);
        }

        private static String env(String key, String fallback) {
            String value = System.getenv(key);
            return (value == null || value.isBlank()) ? fallback : value;
        }
    }
}