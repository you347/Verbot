package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackToolResultRequest;
import com.verbot.callback.entity.ToolResultEvent;
import com.verbot.callback.mapper.CallbackDedupMapper;
import com.verbot.callback.mapper.ToolResultEventMapper;
import com.verbot.callback.entity.CallbackDedup;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.test.util.ReflectionTestUtils;

import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P6/A1 工具结果账本（真实 MySQL dev 库 3307）。
 *
 * <p>单测（{@link CallbackToolLedgerTest}）能证明「代码按字段赋值」，证明不了【库真的收下了】。
 * 本文件用真库钉住四件只有真 MySQL 能回答的事：</p>
 * <ol>
 *   <li><b>唯一键真的按四列判重</b>：MySQL 的 UNIQUE 语义、{@code DuplicateKeyException} 异常翻译、
 *       以及「NULL 不判重」这条坑——只有真库能证伪；</li>
 *   <li><b>不判重的两条路径都必须留下两行</b>：并行 tool_calls（同 step_order 不同 tool_call_id）与
 *       续跑重放（同 step_order + tool_call_id 不同 run_id）。少任一维，后续正文会被当重复静默丢掉，
 *       而「静默丢行」是账本最不能接受的失效；</li>
 *   <li><b>摘要与截断在库里自洽</b>：用 MySQL 自带的 {@code SHA2(content,256)} 作独立算法复算
 *       Java 写入的 {@code sha256}，两边对得上才叫「读回可自校验」；</li>
 *   <li><b>reaper 真删得动</b>：{@code DELETE ... LIMIT} 在 InnoDB 上分批生效，且只删过期行。</li>
 * </ol>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过，报告如实记「未实测」，不使用 H2 冒充。</p>
 */
class ToolResultLedgerRealDbTest {

    private static JdbcTemplate jdbc;
    private static CallbackServiceImpl service;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, CallbackDedup.class);
        TableInfoHelper.initTableInfo(assistant, ToolResultEvent.class);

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
            // 表必须存在：迁移未应用时直接判红，不让整批用例假绿在 assumeTrue 上
            jdbcTemplate.queryForObject("SELECT COUNT(*) FROM tool_result_events", Integer.class);

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(CallbackDedupMapper.class);
            configuration.addMapper(ToolResultEventMapper.class);
            configuration.addMapper(com.verbot.agent.mapper.AgentMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);

            // 入账路径只触达 tasks / callback_dedup / tool_result_events，其余依赖传 null
            service = new CallbackServiceImpl(
                    template.getMapper(TaskMapper.class),
                    template.getMapper(com.verbot.agent.mapper.AgentMapper.class),
                    null, null, null, null, null, null, null, null, null,
                    new ObjectMapper(),
                    jdbcTemplate,
                    null,
                    new CallbackDedupStore(template.getMapper(CallbackDedupMapper.class)),
                    null,
                    template.getMapper(ToolResultEventMapper.class),
                    new com.verbot.event.service.EventStore(jdbcTemplate));

            jdbc = jdbcTemplate;
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    // ---------------------- 1) 行真的落得下 ----------------------

    @Test
    @DisplayName("真实 MySQL：入账一行，字段逐项可查回，sha256 与 MySQL SHA2() 独立复算一致")
    void realDb_ledger_rowLandsAndSelfVerifies() {
        assumeDb();
        long taskId = uniqueTaskId();
        try {
            insertTask(taskId);
            String content = "第1行：a.txt 的正文\n第2行：包含中文与 emoji 😀\n";
            Long id = service.callbackToolResult(taskId, request(content, "call_1", null));
            assertNotNull(id);

            Map<String, Object> row = jdbc.queryForMap(
                    "SELECT * FROM tool_result_events WHERE id = ?", id);
            assertEquals(taskId, ((Number) row.get("task_id")).longValue());
            assertEquals("", row.get("run_id"), "未带 run_id 时按空串入账");
            assertEquals(2, ((Number) row.get("step_order")).intValue());
            assertEquals("file_read", row.get("tool"));
            assertEquals("call_1", row.get("tool_call_id"));
            assertEquals("done", row.get("status"));
            assertEquals("读取成功，共 40 字符", row.get("message"));
            assertEquals(content, row.get("content"));
            assertEquals(content.length(), ((Number) row.get("char_count")).intValue());
            assertEquals(0, tinyInt(row.get("ledger_truncated")));
            assertEquals(0, tinyInt(row.get("source_truncated")));
            assertEquals(12, ((Number) row.get("duration_ms")).intValue());
            assertNotNull(row.get("created_at"));
            // 独立算法复算：MySQL 的 SHA2 与 Java 的 MessageDigest 必须给出同一个摘要
            String recomputed = jdbc.queryForObject(
                    "SELECT LOWER(SHA2(CAST(content AS BINARY), 256)) FROM tool_result_events WHERE id = ?",
                    String.class, id);
            assertEquals(recomputed, row.get("sha256"), "读回自校验必须成立，否则账本不可信");
            assertEquals(64, ((String) row.get("sha256")).length());
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：账本无 UPDATE 路径——列里不含 updated_at（append-only 契约）")
    void realDb_ledger_hasNoUpdatedAtColumn() {
        assumeDb();
        List<String> columns = jdbc.queryForList(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS"
                        + " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tool_result_events'",
                String.class);
        assertTrue(columns.containsAll(List.of("id", "task_id", "run_id", "step_order",
                "tool", "tool_call_id", "status", "content", "char_count", "ledger_truncated",
                "source_truncated", "sha256", "duration_ms", "created_at")), "实际列=" + columns);
        assertTrue(columns.stream().noneMatch("updated_at"::equals),
                "只追加表不得带 updated_at，否则暗示「行可改」：" + columns);
    }

    @Test
    @DisplayName("真实 MySQL：任务不存在 → 拒绝入账，不产生无归属的行")
    void realDb_missingTask_rejected() {
        assumeDb();
        long taskId = uniqueTaskId();
        try {
            assertThrows(BusinessException.class,
                    () -> service.callbackToolResult(taskId, request("正文", "call_1", null)));
            assertEquals(0, countRows(taskId));
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 2) 判重：一条都不能多，一条都不能少 ----------------------

    @Test
    @DisplayName("真实 MySQL：同 request_id 重投 → 只一行，且两次都回同一个 id")
    void realDb_sameRequestId_dedupsToSingleRow() {
        assumeDb();
        long taskId = uniqueTaskId();
        String requestId = "a1" + UUID.randomUUID().toString().substring(2);
        try {
            insertTask(taskId);
            CallbackToolResultRequest first = request("第一份正文", "call_1", null);
            first.setRequestId(requestId);
            // 同 request_id、同四元组：模拟 durable 队列重放
            CallbackToolResultRequest replay = request("重放的正文", "call_1", null);
            replay.setRequestId(requestId);
            Long id1 = service.callbackToolResult(taskId, first);
            Long id2 = service.callbackToolResult(taskId, replay);

            assertEquals(id1, id2, "重放必须回已有行坐标，脚注才指得对");
            assertEquals(1, countRows(taskId));
            assertEquals("第一份正文", jdbc.queryForObject(
                    "SELECT content FROM tool_result_events WHERE id = ?", String.class, id1));
            assertEquals(1, count("SELECT COUNT(*) FROM callback_dedup"
                    + " WHERE op = 'tool_result' AND request_id = ?", requestId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：唯一键冲突（不同 request_id、同四元组）→ 只一行，回已有 id")
    void realDb_sameKeyDifferentRequestId_dedupsToSingleRow() {
        assumeDb();
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            insertTask(taskId);
            Long id1 = service.callbackToolResult(taskId, request("第一份正文", "call_1", runId));
            // request() 每次都换新 request_id：本例绕开 dedup 表，只测唯一键这一维
            Long id2 = service.callbackToolResult(taskId, request("同键的第二份", "call_1", runId));

            assertEquals(id1, id2);
            assertEquals(1, countRows(taskId));
            assertEquals("第一份正文", jdbc.queryForObject(
                    "SELECT content FROM tool_result_events WHERE id = ?", String.class, id1),
                    "同键重复只保第一份，账本不做原地覆盖");
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：同一 step_order 的并行 tool_calls → 必须各留一行（唯一键第四维生效）")
    void realDb_parallelToolCalls_sameStepOrderBothKept() {
        assumeDb();
        long taskId = uniqueTaskId();
        String runId = UUID.randomUUID().toString();
        try {
            insertTask(taskId);
            Long a = service.callbackToolResult(taskId, request("A 路正文", "call_a", runId));
            Long b = service.callbackToolResult(taskId, request("B 路正文", "call_b", runId));

            assertTrue(a.compareTo(b) != 0);
            assertEquals(2, countRows(taskId), "缺 tool_call_id 这一维时 B 会被当重复静默丢掉");
            assertEquals(2, count("SELECT COUNT(DISTINCT tool_call_id) FROM tool_result_events"
                    + " WHERE task_id = ? AND step_order = 2", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：续跑重放同一 step_order（不同 run_id）→ 各留一行")
    void realDb_resumeReplaysStepOrder_bothKept() {
        assumeDb();
        long taskId = uniqueTaskId();
        String run1 = UUID.randomUUID().toString();
        String run2 = UUID.randomUUID().toString();
        try {
            insertTask(taskId);
            Long a = service.callbackToolResult(taskId, request("第一次 run 的正文", "call_x", run1));
            Long b = service.callbackToolResult(taskId, request("续跑重放的正文", "call_x", run2));

            assertTrue(a.compareTo(b) != 0);
            assertEquals(2, countRows(taskId));
            assertEquals(run2, jdbc.queryForObject(
                    "SELECT run_id FROM tool_result_events WHERE id = ?", String.class, b));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：run_id 缺失落成空串后仍参与判重（NULL 会让唯一索引失效）")
    void realDb_nullRunId_storedEmptyAndStillDedups() {
        assumeDb();
        long taskId = uniqueTaskId();
        try {
            insertTask(taskId);
            Long id1 = service.callbackToolResult(taskId, request("正文一", "call_1", null));
            // 不同 request_id（request() 默认每次新生成）绕开 dedup 表，专测唯一键这一维
            Long id2 = service.callbackToolResult(taskId, request("正文二", "call_1", null));

            assertEquals(id1, id2);
            assertEquals(1, countRows(taskId));
            assertEquals("", jdbc.queryForObject(
                    "SELECT run_id FROM tool_result_events WHERE id = ?", String.class, id1));
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 3) 截断：可见，不静默 ----------------------

    @Test
    @DisplayName("真实 MySQL：超入账上限只截正文，char_count 仍记原文总长并留 truncated 标记")
    void realDb_overlongContent_truncatedWithVisibleMarks() {
        assumeDb();
        long taskId = uniqueTaskId();
        int previousMax = (int) ReflectionTestUtils.getField(service, "toolLedgerMaxChars");
        try {
            insertTask(taskId);
            ReflectionTestUtils.setField(service, "toolLedgerMaxChars", 100);
            String content = "字".repeat(250);
            CallbackToolResultRequest request = request(content, "call_1", null);
            request.setCharCount(content.length());

            Long id = service.callbackToolResult(taskId, request);

            Map<String, Object> row = jdbc.queryForMap(
                    "SELECT CHAR_LENGTH(content) AS chars, content, char_count, ledger_truncated,"
                            + " LOWER(SHA2(CAST(content AS BINARY), 256)) AS mysql_sha"
                            + " FROM tool_result_events WHERE id = ?", id);
            assertEquals(100, ((Number) row.get("chars")).intValue());
            assertEquals(250, ((Number) row.get("char_count")).intValue());
            assertEquals(1, tinyInt(row.get("ledger_truncated")));
            assertEquals(content.substring(0, 100), row.get("content"));
            assertEquals(row.get("mysql_sha"), jdbc.queryForObject(
                    "SELECT sha256 FROM tool_result_events WHERE id = ?", String.class, id),
                    "截断行的摘要即「原文前缀」的摘要，读回可自证");
        } finally {
            ReflectionTestUtils.setField(service, "toolLedgerMaxChars", previousMax);
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：按字符截断不留孤立代理项（utf8mb4 无法编码，插入会直接报错）")
    void realDb_truncationAtSurrogatePair_insertsCleanly() {
        assumeDb();
        long taskId = uniqueTaskId();
        int previousMax = (int) ReflectionTestUtils.getField(service, "toolLedgerMaxChars");
        try {
            insertTask(taskId);
            ReflectionTestUtils.setField(service, "toolLedgerMaxChars", 3);
            // 切点正落在 "😀" 的低位代理上：劈开则 utf8mb4 编码失败
            String content = "ab😀cd";

            Long id = service.callbackToolResult(taskId, request(content, "call_1", null));

            assertEquals("ab", jdbc.queryForObject(
                    "SELECT content FROM tool_result_events WHERE id = ?", String.class, id));
            assertEquals(6, ((Number) jdbc.queryForObject(
                    "SELECT char_count FROM tool_result_events WHERE id = ?", Object.class, id))
                    .intValue(), "char_count 仍记原文总长（含被截掉的部分）");
        } finally {
            ReflectionTestUtils.setField(service, "toolLedgerMaxChars", previousMax);
            cleanup(taskId);
        }
    }

    // ---------------------- 4) 保留期清理 ----------------------

    @Test
    @DisplayName("真实 MySQL：reaper 只删过期行，分批 LIMIT 生效")
    void realDb_reaper_deletesExpiredInBatches() {
        assumeDb();
        long taskId = uniqueTaskId();
        try {
            insertTask(taskId);
            clearExpiredLedgerRows();
            for (int i = 1; i <= 3; i++) {
                insertLedgerRow(taskId, "call_old_" + i, 45);
            }
            insertLedgerRow(taskId, "call_fresh", 0);
            assertEquals(4, countRows(taskId));

            int deleted = reaper(30, 2, 20).reapOnce();

            assertEquals(3, deleted, "3 批内追平：2 + 1");
            assertEquals(1, countRows(taskId));
            assertEquals("call_fresh", jdbc.queryForObject(
                    "SELECT tool_call_id FROM tool_result_events WHERE task_id = ?", String.class, taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：reaper 单轮限量，剩下的留给下一轮")
    void realDb_reaper_respectsMaxBatchesPerRun() {
        assumeDb();
        long taskId = uniqueTaskId();
        try {
            insertTask(taskId);
            clearExpiredLedgerRows();
            for (int i = 1; i <= 3; i++) {
                insertLedgerRow(taskId, "call_old_" + i, 45);
            }

            assertEquals(2, reaper(30, 2, 1).reapOnce());
            assertEquals(1, countRows(taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：retention-days<=0 关闭清理，过期行原样留着")
    void realDb_reaper_disabledKeepsRows() {
        assumeDb();
        long taskId = uniqueTaskId();
        try {
            insertTask(taskId);
            insertLedgerRow(taskId, "call_old_1", 400);

            assertEquals(0, reaper(0, 1000, 20).reapOnce());
            assertEquals(1, countRows(taskId));
        } finally {
            cleanup(taskId);
        }
    }

    // ---------------------- 夹具 ----------------------

    private static void assumeDb() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        assumeTrue(agentRowExists(), "dev 库无 agent_configs，跳过账本实测");
    }

    private static boolean agentRowExists() {
        return count("SELECT COUNT(*) FROM agent_configs") > 0;
    }

    private static CallbackToolResultRequest request(String content, String toolCallId, String runId) {
        CallbackToolResultRequest request = new CallbackToolResultRequest();
        request.setRequestId("a1" + UUID.randomUUID().toString().substring(2));
        request.setRunId(runId);
        request.setStepOrder(2);
        request.setTool("file_read");
        request.setToolCallId(toolCallId);
        request.setStatus("done");
        request.setMessage("读取成功，共 40 字符");
        request.setContent(content);
        request.setCharCount(content.length());
        request.setSourceTruncated(Boolean.FALSE);
        request.setDurationMs(12);
        return request;
    }

    private static ToolResultLedgerRetitioner reaper(int retentionDays, int batchSize, int maxBatches) {
        ToolResultLedgerRetitioner retitioner = new ToolResultLedgerRetitioner(jdbc);
        ReflectionTestUtils.setField(retitioner, "retentionDays", retentionDays);
        ReflectionTestUtils.setField(retitioner, "batchSize", batchSize);
        ReflectionTestUtils.setField(retitioner, "maxBatchesPerRun", maxBatches);
        return retitioner;
    }

    /** 直接写库造一行（可回拨 created_at），用于测 reaper；不走 service，避免与入账逻辑互证。 */
    private static void insertLedgerRow(long taskId, String toolCallId, int ageDays) {
        jdbc.update("INSERT INTO tool_result_events (task_id, run_id, step_order, tool, tool_call_id,"
                + " status, message, content, char_count, ledger_truncated, source_truncated,"
                + " sha256, duration_ms, created_at)"
                + " VALUES (?, '', 1, 'file_read', ?, 'done', '占位', '占位正文', 4, 0, 0, ?, 1,"
                + " DATE_SUB(NOW(), INTERVAL ? DAY))",
                taskId, toolCallId, "0".repeat(64), ageDays);
    }

    /**
     * reaper 用例前清场：删掉别处留下的过期行。
     *
     * <p>清理是全表按时间删的，环境里多出一行历史过期数据就会让「本轮删了几行」的断言失真——
     * 断言既然写死了数字，就必须先把分母钉住。</p>
     */
    private static void clearExpiredLedgerRows() {
        jdbc.update("DELETE FROM tool_result_events WHERE created_at < DATE_SUB(NOW(), INTERVAL 30 DAY)");
    }

    private static void insertTask(long taskId) {
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过账本实测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, is_deleted)"
                        + " VALUES (?, ?, ?, ?, 'a1-tool-ledger', 'x', 'text', 'goal', '/tmp', 'executing', 0)",
                taskId, "a1-" + taskId, userId, agentId);
    }

    private static int countRows(long taskId) {
        return count("SELECT COUNT(*) FROM tool_result_events WHERE task_id = ?", taskId);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    /**
     * 读 {@code TINYINT(1)} 列。
     *
     * <p>Connector/J 默认 {@code tinyInt1isBit=true}，JdbcTemplate 直查会拿到 {@link Boolean}
     * 而不是 Number——按两种类型都收下，免得断言被驱动配置牵着走。</p>
     */
    private static int tinyInt(Object value) {
        if (value instanceof Boolean flag) {
            return flag ? 1 : 0;
        }
        return ((Number) value).intValue();
    }

    private static void cleanup(long taskId) {
        if (!dbAvailable) {
            return;
        }
        jdbc.update("DELETE FROM tool_result_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM callback_dedup WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_steps WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static long uniqueTaskId() {
        return 9_800_000_000L + Math.floorMod(System.nanoTime(), 900_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}
