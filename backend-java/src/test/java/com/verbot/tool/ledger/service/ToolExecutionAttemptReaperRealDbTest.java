package com.verbot.tool.ledger.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.testsupport.RealDbTestSupport;
import com.verbot.tool.ledger.config.ToolLedgerProperties;
import com.verbot.tool.ledger.entity.ToolExecutionAttempt;
import com.verbot.tool.ledger.mapper.ToolExecutionAttemptMapper;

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

import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * H2-01 attempt TTL 清理 RealDb 测试：真实测试库验证删除谓词。
 *
 * <p>只看断言不看注释：过期终态被删、未过期保留、活跃（running）保留、
 * 缺 {@code finished_at} 的脏行保留、批量上限生效、不级联 {@code tool_executions}。</p>
 *
 * <p>库不可用（未配置 {@code verbot_test}）时按 JUnit Assumption 显式 skip 并输出原因，
 * 不静默跳过、不用 H2 冒充（与 {@code HarnessJobRealDbTest} 同一口径）。</p>
 */
class ToolExecutionAttemptReaperRealDbTest {

    private static final int RETENTION_HOURS = 168;

    private static final String MARKER_PREFIX = "h2r-";

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    private static JdbcTemplate jdbc;

    private static ToolExecutionAttemptMapper mapper;

    private static ToolExecutionAttemptReaper reaper;

    private static boolean attemptTablePresent;

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, ToolExecutionAttempt.class);

        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            jdbc = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(ToolExecutionAttemptMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(ToolExecutionAttemptMapper.class);

            Long tableCount = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM information_schema.tables"
                            + " WHERE table_schema = DATABASE() AND table_name = 'tool_execution_attempts'",
                    Long.class);
            attemptTablePresent = tableCount != null && tableCount > 0;
            if (!attemptTablePresent) {
                unavailableReason = "测试库缺少 tool_execution_attempts（请先跑 test-db-init）";
                dbAvailable = false;
                return;
            }

            ToolLedgerProperties properties = new ToolLedgerProperties();
            // reaper 默认关闭（安全默认）；RealDb 用例显式打开
            properties.setAttemptReaperEnabled(true);
            properties.setAttemptRetentionHours(RETENTION_HOURS);
            reaper = new ToolExecutionAttemptReaper(mapper, properties);
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanup() {
        if (!dbAvailable || jdbc == null) {
            return;
        }
        jdbc.update("DELETE FROM tool_execution_attempts WHERE execution_id LIKE ?",
                MARKER_PREFIX + "%");
        jdbc.update("DELETE FROM tool_executions WHERE execution_id LIKE ?", MARKER_PREFIX + "%");
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        jdbc.update("DELETE FROM tool_execution_attempts WHERE execution_id LIKE ?",
                MARKER_PREFIX + "%");
    }

    @Test
    @DisplayName("过期终态（succeeded/failed/unknown）被清；未过期、running、finished_at=NULL 全部保留")
    void reap_deletesOnlyExpiredTerminal() {
        String expiredExecution = newExecutionId();
        String freshExecution = newExecutionId();
        String runningExecution = newExecutionId();
        String dirtyExecution = newExecutionId();

        insertAttempt(expiredExecution, 1, "succeeded", 200);
        insertAttempt(expiredExecution, 2, "failed", 200);
        insertAttempt(expiredExecution, 3, "unknown", 200);
        insertAttempt(freshExecution, 1, "succeeded", 1);
        insertRunningAttempt(runningExecution, 1, 200);
        insertFinishedNullAttempt(dirtyExecution, 1, "failed", 200);

        ToolExecutionAttemptReaper.ReapStats stats = reaper.reapOnce();

        assertTrue(stats.ok(), "清理必须成功");
        assertEquals(0, countByExecution(expiredExecution), "三条过期终态必须全部被清");
        assertEquals(0, countExpiredIn(expiredExecution), "清理后不得残留过期行");
        assertEquals(1, countByExecution(freshExecution), "未过期终态必须保留");
        assertEquals(1, countByExecution(runningExecution), "活跃 running 必须保留");
        assertEquals(1, countByExecution(dirtyExecution),
                "finished_at 为 NULL 的终态属脏数据，不猜不删");
    }

    @Test
    @DisplayName("批量上限生效：10 条过期只删 4 条，剩 6 条留给下一轮")
    void reap_batchLimitStopsAtConfiguredSize() {
        String execution = newExecutionId();
        for (int i = 1; i <= 10; i++) {
            insertAttempt(execution, i, i % 2 == 0 ? "failed" : "succeeded", 200);
        }

        ToolLedgerProperties smallBatch = new ToolLedgerProperties();
        smallBatch.setAttemptReaperEnabled(true);
        smallBatch.setAttemptRetentionHours(RETENTION_HOURS);
        smallBatch.setAttemptReaperBatchSize(4);
        ToolExecutionAttemptReaper.ReapStats stats =
                new ToolExecutionAttemptReaper(mapper, smallBatch).reapOnce();

        assertTrue(stats.ok());
        assertEquals(4, stats.deleted(), "单轮不得超过批量上限");
        assertEquals(6, stats.skipped(), "跳过数必须反映剩余积压");
        assertEquals(6, countByExecution(execution), "未清完的 6 条必须还在");
        assertEquals(6, countExpiredIn(execution));
    }

    @Test
    @DisplayName("不级联主表：删 attempt 后 tool_executions 行仍在")
    void reap_doesNotCascadeExecutions() {
        String execution = newExecutionId();
        insertExecution(execution);
        insertAttempt(execution, 1, "succeeded", 200);

        reaper.reapOnce();

        assertEquals(0, countByExecution(execution), "过期 attempt 应被删");
        Long executions = jdbc.queryForObject(
                "SELECT COUNT(*) FROM tool_executions WHERE execution_id = ?",
                Long.class, execution);
        assertEquals(1L, executions, "逻辑调用主表是真源，绝不能被级联删除");
    }

    // ------------------------------------------------------------------
    // fixtures
    // ------------------------------------------------------------------

    /** execution_id 是 VARCHAR(36)：前缀 4 位 + 32 位 hex 恰好 36，便于按前缀清理。 */
    private static String newExecutionId() {
        return MARKER_PREFIX + UUID.randomUUID().toString().replace("-", "");
    }

    private static void insertAttempt(String executionId, int attemptNo, String state, int ageHours) {
        jdbc.update("INSERT INTO tool_execution_attempts"
                        + " (attempt_id, execution_id, attempt_no, state, started_at, finished_at)"
                        + " VALUES (?,?,?,?, DATE_SUB(NOW(3), INTERVAL ? HOUR),"
                        + "         DATE_SUB(NOW(3), INTERVAL ? HOUR))",
                UUID.randomUUID().toString(), executionId, attemptNo, state, ageHours, ageHours);
    }

    private static void insertRunningAttempt(String executionId, int attemptNo, int ageHours) {
        jdbc.update("INSERT INTO tool_execution_attempts"
                        + " (attempt_id, execution_id, attempt_no, state, started_at, finished_at)"
                        + " VALUES (?,?,?,'running', DATE_SUB(NOW(3), INTERVAL ? HOUR), NULL)",
                UUID.randomUUID().toString(), executionId, attemptNo, ageHours);
    }

    private static void insertFinishedNullAttempt(String executionId, int attemptNo,
                                                  String state, int ageHours) {
        jdbc.update("INSERT INTO tool_execution_attempts"
                        + " (attempt_id, execution_id, attempt_no, state, started_at, finished_at)"
                        + " VALUES (?,?,?,?, DATE_SUB(NOW(3), INTERVAL ? HOUR), NULL)",
                UUID.randomUUID().toString(), executionId, attemptNo, state, ageHours);
    }

    private static void insertExecution(String executionId) {
        jdbc.update("INSERT INTO tool_executions"
                        + " (execution_id, idempotency_key, task_id, step_order, tool_call_id, tool,"
                        + "  args_hash, args_preview, state, attempt_count, created_at, updated_at)"
                        + " VALUES (?,?,?,0,'call-1','shell_exec',?, 'reaper fixture','succeeded',1,"
                        + "         NOW(3), NOW(3))",
                executionId, sha256(executionId), 1L, sha256(executionId + "-args"));
    }

    private static String sha256(String raw) {
        try {
            byte[] digest = java.security.MessageDigest.getInstance("SHA-256")
                    .digest(raw.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            return java.util.HexFormat.of().formatHex(digest);
        } catch (java.security.NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static int countByExecution(String executionId) {
        Integer count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM tool_execution_attempts WHERE execution_id = ?",
                Integer.class, executionId);
        return count == null ? 0 : count;
    }

    private static int countExpiredIn(String executionId) {
        Integer count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM tool_execution_attempts WHERE execution_id = ?"
                        + " AND state IN ('succeeded','failed','unknown')"
                        + " AND finished_at IS NOT NULL"
                        + " AND finished_at < DATE_SUB(NOW(3), INTERVAL " + RETENTION_HOURS + " HOUR)",
                Integer.class, executionId);
        return count == null ? 0 : count;
    }
}
