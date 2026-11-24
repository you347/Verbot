package com.verbot.testsupport;

import org.junit.jupiter.api.Assumptions;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import javax.sql.DataSource;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * RealDb 测试统一入口（V2-A5，test-only）。
 *
 * <p><b>库隔离</b>：所有 RealDb 测试只允许连接测试库，默认 {@code verbot_test}。
 * 连接参数优先读 {@code VERBOT_TEST_MYSQL_HOST/PORT/USERNAME/PASSWORD}，缺省回落
 * {@code MYSQL_HOST/PORT/USERNAME/PASSWORD}；库名只读 {@code VERBOT_TEST_MYSQL_DATABASE}
 * （缺省 {@code verbot_test}），<b>永不读取 {@code MYSQL_DATABASE}</b>。</p>
 *
 * <p><b>Guard</b>：库名必须是 {@code verbot_test} 或以 {@code _test} 结尾；{@code verbot}
 * 等任何非测试库一律 refuse（{@link IllegalArgumentException}），绝不回落到 dev 库。</p>
 *
 * <p><b>引导/基线</b>：连上后先校验关键表存在；缺表时不自动 DDL，返回明确原因提示运行
 * {@code scripts/test-db-init.ps1}。表齐全时写入固定 ID 的测试基线（用户/密钥/Agent/技能），
 * 使用 {@code INSERT IGNORE} 幂等，仅供测试库使用；测试自身负责清理各自造的业务行。</p>
 *
 * <p><b>失败口径</b>：测试库不可用时 {@link #assumeAvailable()} 以 JUnit Assumption
 * 显式 skip 并输出原因；不静默跳过、不用 H2 冒充。</p>
 */
public final class RealDbTestSupport {

    /** 固定测试库名（可用 VERBOT_TEST_MYSQL_DATABASE 覆盖，但必须以 _test 结尾）。 */
    public static final String DEFAULT_DATABASE = "verbot_test";

    /** 测试基线：主用户 / 主 Agent（TaskMandateServiceTest 等既有夹具按 id=1 取用）。 */
    public static final long BASELINE_USER_ID = 1L;

    public static final long BASELINE_AGENT_ID = 1L;

    /** 测试基线：第二用户 / 其 Agent（跨用户 404 用例）。 */
    public static final long OTHER_USER_ID = 2L;

    public static final long OTHER_AGENT_ID = 3L;

    /** 测试基线：主用户下的第二个 Agent（跨 Agent 用例）。 */
    public static final long SECOND_AGENT_ID = 2L;

    private static final String DEFAULT_HOST = "localhost";

    private static final String DEFAULT_PORT = "3307";

    private static final String DEFAULT_USERNAME = "root";

    /** 引导脚本必须建出的关键表；缺任何一张都提示先跑引导脚本。 */
    private static final List<String> REQUIRED_TABLES = List.of(
            "users", "api_keys", "agent_configs", "skills", "agent_skills",
            "tasks", "task_steps", "sessions", "work_reports", "llm_usage",
            "task_mandates", "task_runs", "task_events", "callback_dedup",
            "task_slots", "task_slot_scopes", "tool_result_events", "team_templates");

    private static volatile Boolean available;

    private static String unavailableReason = "";

    private static JdbcTemplate jdbcTemplate;

    private static volatile DataSource dataSource;

    private RealDbTestSupport() {
    }

    // ------------------------------------------------------------------
    // 连接参数与 guard
    // ------------------------------------------------------------------

    public static String host() {
        return firstNonBlank(System.getenv("VERBOT_TEST_MYSQL_HOST"), System.getenv("MYSQL_HOST"),
                DEFAULT_HOST);
    }

    public static String port() {
        return firstNonBlank(System.getenv("VERBOT_TEST_MYSQL_PORT"), System.getenv("MYSQL_PORT"),
                DEFAULT_PORT);
    }

    public static String username() {
        return firstNonBlank(System.getenv("VERBOT_TEST_MYSQL_USERNAME"),
                System.getenv("MYSQL_USERNAME"), DEFAULT_USERNAME);
    }

    /** 只返回口令本身，禁止打印/落盘；缺省读现有 application-dev.yml 的默认值。 */
    public static String password() {
        return firstNonBlank(System.getenv("VERBOT_TEST_MYSQL_PASSWORD"),
                System.getenv("MYSQL_PASSWORD"), existingDevPasswordDefault());
    }

    /**
     * 从现有默认配置读取口令缺省值（application-dev.yml 的
     * {@code password: ${MYSQL_PASSWORD:default}}），不在测试代码里另存明文。
     */
    private static String existingDevPasswordDefault() {
        try (java.io.InputStream in =
                     RealDbTestSupport.class.getResourceAsStream("/application-dev.yml")) {
            if (in == null) {
                return "";
            }
            String text = new String(in.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8);
            java.util.regex.Matcher matcher = java.util.regex.Pattern
                    .compile("(?m)^\\s*password:\\s*\\$\\{MYSQL_PASSWORD:([^}]*)}")
                    .matcher(text);
            return matcher.find() ? matcher.group(1).trim() : "";
        } catch (RuntimeException | java.io.IOException e) {
            return "";
        }
    }

    /** 当前测试库名；非法配置直接 refuse。 */
    public static String database() {
        return resolveDatabase(System.getenv());
    }

    /**
     * 解析并校验测试库名（包内可见便于单测 guard）。
     *
     * @throws IllegalArgumentException 库名为空、{@code verbot} 或非 {@code _test} 后缀
     */
    static String resolveDatabase(Map<String, String> env) {
        String configured = trimToEmpty(env.get("VERBOT_TEST_MYSQL_DATABASE"));
        String database = configured.isEmpty() ? DEFAULT_DATABASE : configured;
        if ("verbot".equalsIgnoreCase(database) || !database.toLowerCase().endsWith("_test")) {
            throw new IllegalArgumentException(
                    "RealDb 测试拒绝连接非测试库 '" + database
                            + "'：只允许 verbot_test 或以 _test 结尾的库（不读取 MYSQL_DATABASE）");
        }
        return database;
    }

    public static String jdbcUrl() {
        return jdbcUrl(database());
    }

    public static String jdbcUrl(String database) {
        return "jdbc:mysql://" + host() + ":" + port() + "/" + database
                + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
    }

    /**
     * 进程内唯一 DataSource（不连接、不校验；供 Spring 上下文/事务/MyBatis 共享）。
     *
     * <p>必须单例：同一测试内 JdbcTemplate、MyBatis SqlSessionFactory、TransactionTemplate
     * 若各自 new 一个 DataSource，事务管理器与写入连接将不是同一个，回滚断言会失真。</p>
     */
    public static DataSource dataSource() {
        DataSource current = dataSource;
        if (current == null) {
            synchronized (RealDbTestSupport.class) {
                current = dataSource;
                if (current == null) {
                    DriverManagerDataSource created =
                            new DriverManagerDataSource(jdbcUrl(), username(), password());
                    created.setDriverClassName("com.mysql.cj.jdbc.Driver");
                    dataSource = created;
                    current = created;
                }
            }
        }
        return current;
    }

    /** 可打印的目标描述（绝不含口令）。 */
    public static String describeTarget() {
        return username() + "@" + host() + ":" + port() + "/" + database();
    }

    public static synchronized boolean isAvailable() {
        return initialize();
    }

    public static String unavailableReason() {
        initialize();
        return unavailableReason;
    }

    /** 不可用时显式 skip（附库名/原因），供各测试类 @BeforeAll/@BeforeEach 调用。 */
    public static void assumeAvailable() {
        Assumptions.assumeTrue(initialize(),
                () -> "MySQL 测试库不可用（" + safeTarget() + "）：" + unavailableReason);
    }

    private static String safeTarget() {
        try {
            return describeTarget();
        } catch (RuntimeException e) {
            return "配置非法";
        }
    }

    private static synchronized boolean initialize() {
        if (available != null) {
            return available;
        }
        // guard 违规是配置错误，不吞成 skip：直接抛出，阻止任何 dev 库连接尝试。
        database();
        try {
            JdbcTemplate template = new JdbcTemplate(dataSource());
            template.queryForObject("SELECT 1", Integer.class);
            List<String> missing = missingTables(template);
            if (!missing.isEmpty()) {
                unavailableReason = "测试库缺少表 " + missing
                        + "，请先运行 scripts/test-db-init.ps1 引导 verbot_test";
                available = false;
                return false;
            }
            ensureBaseline(template);
            jdbcTemplate = template;
            unavailableReason = "";
            available = true;
        } catch (RuntimeException e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            available = false;
        }
        return available;
    }

    /** 已确认可用时返回共享 JdbcTemplate；不可用时抛错（调用方应先 assumeAvailable）。 */
    public static JdbcTemplate jdbcTemplate() {
        if (!initialize()) {
            throw new IllegalStateException("MySQL 测试库不可用：" + unavailableReason);
        }
        return jdbcTemplate;
    }

    // ------------------------------------------------------------------
    // 关键表校验 / 确定性基线
    // ------------------------------------------------------------------

    private static List<String> missingTables(JdbcTemplate template) {
        String placeholders = String.join(",", REQUIRED_TABLES.stream().map(t -> "?").toList());
        List<String> present = template.queryForList(
                "SELECT table_name FROM information_schema.tables"
                        + " WHERE table_schema = DATABASE() AND table_name IN (" + placeholders + ")",
                String.class, REQUIRED_TABLES.toArray());
        List<String> missing = new ArrayList<>(REQUIRED_TABLES);
        missing.removeAll(present);
        return missing;
    }

    /**
     * 固定 ID 测试基线（幂等）。仅测试库；不删除任何行。
     *
     * <p>说明：TaskMandateServiceTest 等既有用例按 user_id=1 / agent_id=1 取用外键行，
     * 故基线固定为 1/2；新用例应通过 {@link #baseline()} 取用而不是硬编码。</p>
     */
    private static void ensureBaseline(JdbcTemplate template) {
        template.update("INSERT IGNORE INTO users"
                + " (id, username, password_hash, phone, phone_code, status, is_deleted)"
                + " VALUES (?, ?, ?, ?, '+86', 1, 0), (?, ?, ?, ?, '+86', 1, 0)",
                BASELINE_USER_ID, "v2a5_test_owner", "$2a$10$v2a5testonlynotarealhash0000000000000000000000000000000000", "13900000001",
                OTHER_USER_ID, "v2a5_test_other", "$2a$10$v2a5testonlynotarealhash0000000000000000000000000000000000", "13900000002");
        template.update("INSERT IGNORE INTO api_keys"
                + " (id, user_id, provider, alias, encrypted_key, key_mask, model_name, is_active)"
                + " VALUES (1, ?, 'bailian', 'v2a5-test-key', 'dGVzdA==', 'sk-test-****', 'test-model', 0),"
                + " (2, ?, 'bailian', 'v2a5-test-key-b', 'dGVzdA==', 'sk-test-****', 'test-model', 0)",
                BASELINE_USER_ID, OTHER_USER_ID);
        template.update("INSERT IGNORE INTO skills"
                + " (id, skill_code, name, description, parameters, phase, is_active)"
                + " VALUES (1, 'file_read', '文件读取', 'V2-A5 测试基线技能', '{\"path\":\"string\"}', 'P0', 1),"
                + " (2, 'file_write', '文件写入', 'V2-A5 测试基线技能', '{\"path\":\"string\"}', 'P0', 1),"
                + " (3, 'web_search', '联网搜索', 'V2-A5 测试基线技能', '{\"query\":\"string\"}', 'P1', 1)");
        template.update("INSERT IGNORE INTO agent_configs"
                + " (id, user_id, name, role_description, system_prompt, api_key_id, model_name,"
                + "  workspace_path, status, is_deleted)"
                + " VALUES (1, ?, 'v2a5-test-agent', 'V2-A5 测试基线 Agent', 'test-only fixture', 1,"
                + "         'test-model', '/tmp', 'idle', 0),"
                + " (2, ?, 'v2a5-test-agent-2', 'V2-A5 测试基线 Agent 2', 'test-only fixture', 1,"
                + "         'test-model', '/tmp', 'idle', 0),"
                + " (3, ?, 'v2a5-test-agent-b', 'V2-A5 测试基线跨用户 Agent', 'test-only fixture', 2,"
                + "         'test-model', '/tmp', 'idle', 0)",
                BASELINE_USER_ID, BASELINE_USER_ID, OTHER_USER_ID);
        template.update("INSERT IGNORE INTO agent_skills (agent_id, skill_id)"
                + " VALUES (1, 1), (1, 2), (2, 2), (3, 1)");
    }

    /** 主基线（user 1 / agent 1）——所有用例可用，但不属于本测试、不得删除。 */
    public static Baseline baseline() {
        return new Baseline(BASELINE_USER_ID, BASELINE_AGENT_ID,
                OTHER_USER_ID, OTHER_AGENT_ID);
    }

    public record Baseline(long userId, long agentId, long otherUserId, long otherAgentId) {
    }

    // ------------------------------------------------------------------
    // 行数证据辅助（测试库前后 COUNT）
    // ------------------------------------------------------------------

    /** 按给定表顺序 COUNT 测试库行数；用于「测试前后无新增残留」的证据输出。 */
    public static Map<String, Long> countTables(String... tables) {
        JdbcTemplate template = jdbcTemplate();
        Map<String, Long> counts = new LinkedHashMap<>();
        for (String table : tables) {
            Long value = template.queryForObject("SELECT COUNT(*) FROM " + table, Long.class);
            counts.put(table, value == null ? 0L : value);
        }
        return counts;
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value;
            }
        }
        return "";
    }

    private static String trimToEmpty(String value) {
        return value == null ? "" : value.trim();
    }
}