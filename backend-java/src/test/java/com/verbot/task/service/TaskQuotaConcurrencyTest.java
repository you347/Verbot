package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * P5/R7 配额原子性测试（真实 MySQL dev 库 3307）。
 *
 * <p>验证「锁 Agent 行 → COUNT → INSERT」在同一事务内串行化：12 个线程同时对同一 Agent 创建任务，
 * 恰好 8 条成功、其余以 {@link ResultCode#PARAM_INVALID} 拒绝，库中活跃任务数不超过 8。</p>
 *
 * <p>说明：本测试手工装配，不含 Spring 容器，因此用 {@link TransactionTemplate} 显式包住
 * {@code insertWithQuota}，复现生产环境的 {@code @Transactional} 边界；被锁/被计数的表都是真实库。
 * Mandate 签发与配额无关，用 mock 隔离（其落库行为由 TaskMandateServiceTest 覆盖）。</p>
 */
class TaskQuotaConcurrencyTest {

    private static final int MAX_TASKS_PER_AGENT = 8;

    private static JdbcTemplate jdbc;

    private static TaskWriteTxService writeTx;

    private static TransactionTemplate txTemplate;

    private static volatile boolean dbAvailable;

    private static String dbUnavailableReason = "";

    private static long userId;

    private static long agentId;

    private static String agentName;

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);

        String host = envOrDefault("MYSQL_HOST", "localhost");
        String port = envOrDefault("MYSQL_PORT", "3307");
        String user = envOrDefault("MYSQL_USERNAME", "root");
        String password = envOrDefault("MYSQL_PASSWORD", "verbot123");
        String url = "jdbc:mysql://" + host + ":" + port + "/verbot"
                + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
        try {
            DriverManagerDataSource dataSource = new DriverManagerDataSource(url, user, password);
            dataSource.setDriverClassName("com.mysql.cj.jdbc.Driver");
            JdbcTemplate jdbcTemplate = new JdbcTemplate(dataSource);
            jdbcTemplate.queryForObject("SELECT 1", Integer.class);

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(TaskRunMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate sessionTemplate = new SqlSessionTemplate(factory);
            TaskMapper taskMapper = sessionTemplate.getMapper(TaskMapper.class);
            TaskRunMapper runMapper = sessionTemplate.getMapper(TaskRunMapper.class);

            TaskDispatchLimiter dispatchLimiter = new TaskDispatchLimiter(jdbcTemplate, 12, 3);
            TaskRunService runService = new TaskRunService(runMapper, jdbcTemplate, dispatchLimiter,
                    new EventStore(jdbcTemplate));
            TaskMandateService mandates = mock(TaskMandateService.class);
            when(mandates.issue(any())).thenReturn(
                    new TaskMandateService.Mandate(1L, Map.of(), "pv", null));

            jdbc = jdbcTemplate;
            writeTx = new TaskWriteTxService(taskMapper, runService, mandates, dispatchLimiter, jdbcTemplate);
            txTemplate = new TransactionTemplate(new DataSourceTransactionManager(dataSource));

            Map<String, Object> template = jdbcTemplate.queryForMap(
                    "SELECT user_id, api_key_id FROM agent_configs ORDER BY id LIMIT 1");
            userId = ((Number) template.get("user_id")).longValue();
            Object apiKeyId = template.get("api_key_id");
            agentName = "r7-quota-" + UUID.randomUUID();
            jdbcTemplate.update(
                    "INSERT INTO agent_configs (user_id, name, role_description, system_prompt, api_key_id)"
                            + " VALUES (?, ?, 'r7-quota-test', 'r7-quota-test', ?)",
                    userId, agentName, apiKeyId);
            agentId = jdbcTemplate.queryForObject(
                    "SELECT id FROM agent_configs WHERE name = ?", Long.class, agentName);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanupAgent() {
        if (!dbAvailable || jdbc == null) {
            return;
        }
        jdbc.update("DELETE FROM tasks WHERE agent_id = ?", agentId);
        jdbc.update("DELETE FROM agent_configs WHERE id = ?", agentId);
    }

    @Test
    @DisplayName("真实 MySQL：同 Agent 并发创建 12 条，仅 8 条成功且库中不超额")
    void realDb_concurrentCreatesCappedAtEight() throws Exception {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);

        int attempts = 12;
        ExecutorService pool = Executors.newFixedThreadPool(attempts);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<Boolean>> futures = new ArrayList<>();
        try {
            for (int i = 0; i < attempts; i++) {
                final int seq = i;
                futures.add(pool.submit(() -> {
                    start.await();
                    try {
                        txTemplate.executeWithoutResult(status ->
                                writeTx.insertWithQuota(newTask(seq), userId, MAX_TASKS_PER_AGENT));
                        return true;
                    } catch (BusinessException ex) {
                        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
                        return false;
                    }
                }));
            }
            start.countDown();

            int succeeded = 0;
            for (Future<Boolean> future : futures) {
                if (Boolean.TRUE.equals(future.get())) {
                    succeeded++;
                }
            }

            int active = count("SELECT COUNT(*) FROM tasks WHERE agent_id = ?"
                    + " AND parent_task_id IS NULL AND status NOT IN ('done','cancelled','error')", agentId);
            assertEquals(MAX_TASKS_PER_AGENT, succeeded, "并发创建成功数应恰好等于上限");
            assertEquals(MAX_TASKS_PER_AGENT, active, "库中活跃任务数不得突破上限");
        } finally {
            pool.shutdownNow();
        }
    }

    private static Task newTask(int seq) {
        LocalDateTime now = LocalDateTime.now();
        Task task = new Task();
        task.setSessionId("r7-quota-" + seq + "-" + UUID.randomUUID());
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setTitle("r7-quota-test-" + seq);
        task.setInputText("x");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp");
        task.setStatus("created");
        task.setCreatedAt(now);
        task.setUpdatedAt(now);
        return task;
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}