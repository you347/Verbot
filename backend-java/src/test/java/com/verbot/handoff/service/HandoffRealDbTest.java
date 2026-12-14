package com.verbot.handoff.service;

import com.verbot.common.exception.BusinessException;
import com.verbot.handoff.dto.CallbackTaskHandoffData;
import com.verbot.handoff.dto.CallbackTaskHandoffRequest;
import com.verbot.handoff.dto.CallbackTaskHandoffWriteData;
import com.verbot.handoff.repository.JdbcHandoffRepository;
import com.verbot.handoff.support.CanonicalJson;
import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * 交接契约真实 MySQL 测试（CLC-R1 / H1）。
 *
 * <p>只证明真库能回答的事实：JSON 列真的收下 canonical payload、唯一键
 * {@code (task_id, run_id, handoff_hash)} 真的幂等、{@code id DESC LIMIT 1}
 * 真的按 run 过滤、越权/软删真的 404、POST 不更新既有行、读上限真的拒绝。</p>
 *
 * <p>连不上测试库时以 JUnit Assumption 显式跳过并附原因，不用 H2 冒充。</p>
 */
class HandoffRealDbTest {

    private static final long USER_ID = RealDbTestSupport.BASELINE_USER_ID;

    private static final long OTHER_USER_ID = RealDbTestSupport.OTHER_USER_ID;

    private static JdbcTemplate jdbc;

    private static HandoffService service;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            JdbcTemplate template = RealDbTestSupport.jdbcTemplate();
            // 表必须存在：隔离库未加载冻结 schema 时明确跳过并记原因。
            template.queryForObject("SELECT COUNT(*) FROM task_handoffs", Integer.class);
            jdbc = template;
            service = new HandoffService(new JdbcHandoffRepository(template), new ObjectMapper());
            dbAvailable = true;
        } catch (RuntimeException ex) {
            unavailableReason = ex.getClass().getSimpleName() + ": " + ex.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：写入后字段逐项可查回，latest 返回完整对象")
    void realDb_writeThenLatest_roundTrip() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            Map<String, Object> payload = payload(taskId, "run-1", "sess-1", "真实 MySQL 往返");
            CallbackTaskHandoffWriteData write = service.write(taskId, request(USER_ID, payload, "run-1", "sess-1"));

            assertNotNull(write.getId());
            assertFalse(write.isDuplicate());
            assertEquals(sha256Hex(CanonicalJson.canonicalize(payload)), write.getHandoffHash());

            Map<String, Object> row = jdbc.queryForMap(
                    "SELECT task_id, user_id, run_id, session_id, contract_version,"
                            + " handoff_hash, payload_json, created_at"
                            + " FROM task_handoffs WHERE id = ?", write.getId());
            assertEquals(taskId, ((Number) row.get("task_id")).longValue());
            assertEquals(USER_ID, ((Number) row.get("user_id")).longValue());
            assertEquals("run-1", row.get("run_id"));
            assertEquals("sess-1", row.get("session_id"));
            assertEquals(1, ((Number) row.get("contract_version")).intValue());
            assertEquals(write.getHandoffHash(), row.get("handoff_hash"));
            assertNotNull(row.get("created_at"));
            assertEquals("真实 MySQL 往返", jdbc.queryForObject(
                    "SELECT JSON_UNQUOTE(JSON_EXTRACT(payload_json, '$.goal'))"
                            + " FROM task_handoffs WHERE id = ?", String.class, write.getId()));

            CallbackTaskHandoffData latest = service.latest(taskId, USER_ID, null);
            assertEquals(write.getId(), latest.getId());
            assertEquals("真实 MySQL 往返", latest.getPayloadJson().get("goal"));
            assertEquals("run-1", latest.getRunId());
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：同 (task_id, run_id, handoff_hash) 重投只一行，两次同 id")
    void realDb_samePayload_isIdempotent() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            Map<String, Object> payload = payload(taskId, "run-1", "", "幂等");
            CallbackTaskHandoffWriteData first = service.write(taskId,
                    request(USER_ID, payload, "run-1", null));
            CallbackTaskHandoffWriteData replay = service.write(taskId,
                    request(USER_ID, payload, "run-1", null));

            assertEquals(first.getId(), replay.getId());
            assertFalse(first.isDuplicate());
            assertTrue(replay.isDuplicate());
            assertEquals(1, count("SELECT COUNT(*) FROM task_handoffs WHERE task_id = ?", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：latest 可按 run_id 过滤；缺省取全部 run 的 id 最大值")
    void realDb_latestFiltersByRun() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            long runA1 = service.write(taskId,
                    request(USER_ID, payload(taskId, "run-A", "", "A1"), "run-A", null)).getId();
            long runB = service.write(taskId,
                    request(USER_ID, payload(taskId, "run-B", "", "B1"), "run-B", null)).getId();
            long runA2 = service.write(taskId,
                    request(USER_ID, payload(taskId, "run-A", "", "A2"), "run-A", null)).getId();

            assertTrue(runA2 > runA1);
            assertEquals(runA2, service.latest(taskId, USER_ID, null).getId());
            assertEquals(runB, service.latest(taskId, USER_ID, "run-B").getId());
            assertEquals(runA2, service.latest(taskId, USER_ID, "run-A").getId());
            assertEquals("B1", service.latest(taskId, USER_ID, "run-B").getPayloadJson().get("goal"));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：跨用户写入/读取统一 404，且不产生行")
    void realDb_crossUser_returns404AndWritesNothing() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            BusinessException writeError = assertThrows(BusinessException.class,
                    () -> service.write(taskId,
                            request(OTHER_USER_ID, payload(taskId, "", "", "越权"), null, null)));
            assertEquals(40401, writeError.getCode());
            BusinessException readError = assertThrows(BusinessException.class,
                    () -> service.latest(taskId, OTHER_USER_ID, null));
            assertEquals(40401, readError.getCode());
            assertEquals(0, count("SELECT COUNT(*) FROM task_handoffs WHERE task_id = ?", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：软删除任务 → 404")
    void realDb_deletedTask_returns404() {
        assumeDb();
        long taskId = createTask(USER_ID, 1);
        try {
            assertEquals(40401, assertThrows(BusinessException.class,
                    () -> service.write(taskId,
                            request(USER_ID, payload(taskId, "", "", "软删"), null, null))).getCode());
            assertEquals(40401, assertThrows(BusinessException.class,
                    () -> service.latest(taskId, USER_ID, null)).getCode());
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：旁路写入的超限 payload 在读取时 400 拒绝，不截断")
    void realDb_oversizeRead_rejected() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            Map<String, Object> huge = payload(taskId, "", "", "x".repeat(17000));
            String canonical = CanonicalJson.canonicalize(huge);
            assertTrue(canonical.getBytes(StandardCharsets.UTF_8).length > 16384);
            jdbc.update("INSERT INTO task_handoffs"
                            + " (task_id, run_id, session_id, user_id, contract_version,"
                            + " handoff_hash, payload_json) VALUES (?, '', '', ?, 1, ?, ?)",
                    taskId, USER_ID, "f".repeat(64), canonical);

            assertEquals(40001, assertThrows(BusinessException.class,
                    () -> service.latest(taskId, USER_ID, null)).getCode());
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：POST 只追加，不更新既有行/tasks")
    void realDb_postNeverUpdatesExistingRows() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            long firstId = service.write(taskId,
                    request(USER_ID, payload(taskId, "run-1", "", "第一份"), "run-1", null)).getId();
            Map<String, Object> beforeHandoff = jdbc.queryForMap(
                    "SELECT * FROM task_handoffs WHERE id = ?", firstId);
            Map<String, Object> beforeTask = jdbc.queryForMap(
                    "SELECT status, updated_at FROM tasks WHERE id = ?", taskId);

            long secondId = service.write(taskId,
                    request(USER_ID, payload(taskId, "run-1", "", "第二份"), "run-1", null)).getId();

            assertTrue(secondId > firstId);
            assertEquals(beforeHandoff, jdbc.queryForMap(
                    "SELECT * FROM task_handoffs WHERE id = ?", firstId),
                    "既有交接行不得被 UPDATE");
            assertEquals(beforeTask, jdbc.queryForMap(
                    "SELECT status, updated_at FROM tasks WHERE id = ?", taskId),
                    "POST 不得推进/改写任务状态");
            assertEquals(2, count("SELECT COUNT(*) FROM task_handoffs WHERE task_id = ?", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：GET latest 只读，不新增/改写任何行")
    void realDb_latestIsReadOnly() {
        assumeDb();
        long taskId = createTask(USER_ID, 0);
        try {
            service.write(taskId,
                    request(USER_ID, payload(taskId, "run-1", "", "只读"), "run-1", null));
            int before = count("SELECT COUNT(*) FROM task_handoffs WHERE task_id = ?", taskId);
            Map<String, Object> beforeTask = jdbc.queryForMap(
                    "SELECT status, updated_at FROM tasks WHERE id = ?", taskId);

            service.latest(taskId, USER_ID, null);

            assertEquals(before, count("SELECT COUNT(*) FROM task_handoffs WHERE task_id = ?", taskId));
            assertEquals(beforeTask, jdbc.queryForMap(
                    "SELECT status, updated_at FROM tasks WHERE id = ?", taskId));
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：task_handoffs 无 updated_at 列（只追加表结构）")
    void realDb_tableHasNoUpdatedAt() {
        assumeDb();
        List<String> columns = jdbc.queryForList(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS"
                        + " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'task_handoffs'",
                String.class);
        assertTrue(columns.containsAll(List.of("id", "task_id", "run_id", "session_id",
                "user_id", "contract_version", "handoff_hash", "payload_json", "created_at")),
                "实际列=" + columns);
        assertFalse(columns.contains("updated_at"), "只追加表不得带 updated_at：" + columns);
    }

    // ---------------------- 夹具 ----------------------

    private static void assumeDb() {
        assumeTrue(dbAvailable, "MySQL 测试库不可用，未实测：" + unavailableReason);
    }

    private static long createTask(long userId, int deleted) {
        long taskId = uniqueTaskId();
        long agentId = userId == USER_ID
                ? RealDbTestSupport.BASELINE_AGENT_ID : RealDbTestSupport.OTHER_AGENT_ID;
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, is_deleted)"
                        + " VALUES (?, ?, ?, ?, 'h1-handoff', 'x', 'text', 'goal', '/tmp',"
                        + " 'executing', ?)",
                taskId, "h1-" + taskId, userId, agentId, deleted);
        return taskId;
    }

    private static void cleanup(long taskId) {
        if (!dbAvailable) {
            return;
        }
        jdbc.update("DELETE FROM task_handoffs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static long uniqueTaskId() {
        return 7_900_000_000L + Math.floorMod(System.nanoTime(), 900_000_000L);
    }

    private static CallbackTaskHandoffRequest request(long userId, Map<String, Object> payload,
                                                      String runId, String sessionId) {
        CallbackTaskHandoffRequest request = new CallbackTaskHandoffRequest();
        request.setUserId(userId);
        request.setContractVersion(1);
        request.setPayloadJson(payload);
        request.setRunId(runId);
        request.setSessionId(sessionId);
        return request;
    }

    private static Map<String, Object> payload(long taskId, String runId, String sessionId,
                                               String goal) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("contract_version", 1);
        payload.put("task_id", taskId);
        payload.put("run_id", runId);
        payload.put("session_id", sessionId);
        payload.put("stage", "waiting_input");
        payload.put("goal", goal);
        payload.put("acceptance", List.of("hash 稳定"));
        payload.put("hard_constraints", List.of("不修改既有包"));
        payload.put("done", List.of(Map.of("key", "s1", "summary", "写测试",
                "evidence_ref", "task_step:1")));
        payload.put("undone", List.of());
        payload.put("refuted", List.of());
        payload.put("debt", Map.of("ratio", 0.25, "open_omissions", 0, "recipe_hash", ""));
        payload.put("next_action", "跑定向测试");
        payload.put("source_refs", List.of("task_step:1"));
        payload.put("created_at", "2026-12-02T10:00:00Z");
        return payload;
    }

    private static String sha256Hex(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(digest.length * 2);
            for (byte value : digest) {
                hex.append(Character.forDigit((value >> 4) & 0xF, 16));
                hex.append(Character.forDigit(value & 0xF, 16));
            }
            return hex.toString();
        } catch (Exception ex) {
            throw new IllegalStateException(ex);
        }
    }
}
