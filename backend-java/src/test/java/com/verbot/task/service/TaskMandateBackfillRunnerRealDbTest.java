package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.event.service.EventStore;

import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import javax.sql.DataSource;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/B6 授权补发状态过滤（真实 MySQL dev 库 3307，不 mock 数据库层）。
 *
 * <p>整个用例包在一个回滚事务里：Runner 会扫描全库，回滚保证不污染共享 dev 库。
 * 覆盖：终态 {@code done/error/cancelled} 不补发；非终态
 * {@code created/planning/executing/waiting_input/retrying} 全部补发；软删除不补发；
 * 连续执行两次不重复签发、mandate_id 不变。</p>
 */
class TaskMandateBackfillRunnerRealDbTest {

    private static JdbcTemplate jdbc;
    private static TransactionTemplate tx;
    private static TaskMandateBackfillRunner runner;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    private record Owner(long userId, long agentId) {
    }

    @BeforeAll
    static void initRealMysql() {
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
            configuration.addMapper(AgentSkillMapper.class);
            configuration.addMapper(SkillMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);
            TaskMandateService mandateService = new TaskMandateService(jdbcTemplate,
                    template.getMapper(AgentSkillMapper.class),
                    template.getMapper(SkillMapper.class),
                    new ObjectMapper(), new EventStore(jdbcTemplate));

            jdbc = jdbcTemplate;
            tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));
            runner = new TaskMandateBackfillRunner(mandateService, jdbcTemplate);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：只补发非终态；终态/软删除不补发；重复执行不重复签发")
    void realDb_backfill_filtersTerminalAndDeleted_idempotent() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过补发测");
        Owner owner = new Owner(((Number) agents.get(0).get("user_id")).longValue(),
                ((Number) agents.get(0).get("id")).longValue());

        List<Long> nonTerminalIds = new ArrayList<>();
        List<Long> excludedIds = new ArrayList<>();
        for (String status : List.of("created", "planning", "executing", "waiting_input", "retrying")) {
            nonTerminalIds.add(uniqueTaskId());
        }
        for (String status : List.of("done", "cancelled", "error")) {
            excludedIds.add(uniqueTaskId());
        }
        long deletedActive = uniqueTaskId();
        excludedIds.add(deletedActive);
        List<Long> allIds = new ArrayList<>(nonTerminalIds);
        allIds.addAll(excludedIds);

        try {
            tx.executeWithoutResult(status -> {
                String[] nonTerminal = {"created", "planning", "executing", "waiting_input", "retrying"};
                for (int i = 0; i < nonTerminal.length; i++) {
                    insertTask(nonTerminalIds.get(i), nonTerminal[i], 0, owner);
                }
                String[] terminal = {"done", "cancelled", "error"};
                for (int i = 0; i < terminal.length; i++) {
                    insertTask(excludedIds.get(i), terminal[i], 0, owner);
                }
                insertTask(deletedActive, "executing", 1, owner);

                runner.run(null);

                for (Long taskId : nonTerminalIds) {
                    assertNotNull(mandateId(taskId), "非终态任务应被补发授权：task_id=" + taskId);
                    assertEquals(1, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", taskId));
                }
                for (Long taskId : excludedIds) {
                    assertNull(mandateId(taskId), "终态/软删除任务不得补发：task_id=" + taskId);
                    assertEquals(0, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", taskId));
                }

                List<Long> firstMandateIds = nonTerminalIds.stream().map(this::mandateId).toList();
                int mandateCount = count("SELECT COUNT(*) FROM task_mandates");
                runner.run(null);
                assertEquals(mandateCount, count("SELECT COUNT(*) FROM task_mandates"),
                        "重复执行不得新增授权行");
                for (int i = 0; i < nonTerminalIds.size(); i++) {
                    assertEquals(firstMandateIds.get(i), mandateId(nonTerminalIds.get(i)),
                            "重复执行不得改变已回填的 mandate_id");
                    assertEquals(1, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?",
                            nonTerminalIds.get(i)));
                }

                status.setRollbackOnly();
            });
        } finally {
            cleanup(allIds);
        }
    }

    private Long mandateId(long taskId) {
        return jdbc.queryForObject("SELECT mandate_id FROM tasks WHERE id = ?", Long.class, taskId);
    }

    private static void insertTask(long taskId, String status, int isDeleted, Owner owner) {
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, is_deleted)"
                        + " VALUES (?, ?, ?, ?, 'b6-backfill-test', 'x', 'text', 'goal', '/tmp', ?, ?)",
                taskId, "b6-" + taskId, owner.userId(), owner.agentId(), status, isDeleted);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static void cleanup(List<Long> taskIds) {
        if (taskIds.isEmpty()) {
            return;
        }
        String in = String.join(",", taskIds.stream().map(String::valueOf).toList());
        jdbc.update("DELETE FROM task_events WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_mandates WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_steps WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_slots WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_runs WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM tasks WHERE id IN (" + in + ")");
    }

    private static final AtomicInteger TASK_ID_SEQ = new AtomicInteger();

    private static long uniqueTaskId() {
        return 9_740_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}