package com.verbot.harness.recovery.adapters;

import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.CheckpointSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.MandateSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.RecoveryHistory;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.RunSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.TaskSnapshot;
import com.verbot.testsupport.RealDbTestSupport;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * {@link JdbcRecoveryEligibilityPorts} RealDb 测试（H3-02）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖真实 SQL 口径：tasks 软删/状态、task_runs 只取本 task、mandate active=revoked_at 为空、
 * history 只统计 {@code policy=waiting_input_rehang}、checkpoint 经 run 反查 task 后走 HTTP
 * 客户端（测试用假客户端，断言只传 task_id/source_run_id，不直读 Python SQLite）。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每用例独立 task_id，
 * 事后按 task_id 清理本用例造的行，不触碰基线。</p>
 */
class JdbcRecoveryEligibilityPortsRealDbTest {

    private static final long USER_ID = RealDbTestSupport.BASELINE_USER_ID;

    private static final long AGENT_ID = RealDbTestSupport.BASELINE_AGENT_ID;

    private static JdbcTemplate jdbc;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    private static long taskId;

    private static String sourceRunId;

    private static String activeRunId;

    private static RecordingPythonClient pythonClient;

    private static JdbcRecoveryEligibilityPorts ports;

    /** 记录 checkpoint 调用的假客户端（不触网）。 */
    static final class RecordingPythonClient implements RecoveryPythonClient {

        Long lastTaskId;

        String lastSourceRunId;

        RecoveryCheckpointView view = new RecoveryCheckpointView(
                0, "", "waiting_input", 1, "waiting_input", false, false);

        @Override
        public RecoveryCheckpointView fetchCheckpoint(long taskId, String sourceRunId) {
            this.lastTaskId = taskId;
            this.lastSourceRunId = sourceRunId;
            return view;
        }

        @Override
        public void rehang(long taskId, String sourceRunId, String targetRunId,
                           String recoveryId, String policy) {
            throw new AssertionError("ports 不得调用 rehang");
        }
    }

    @BeforeAll
    static void init() {
        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            jdbc = RealDbTestSupport.jdbcTemplate();
            Integer policyColumn = jdbc.queryForObject(
                    "SELECT COUNT(*) FROM information_schema.columns"
                            + " WHERE table_schema = DATABASE()"
                            + "   AND table_name = 'task_run_recoveries' AND column_name = 'policy'",
                    Integer.class);
            if (policyColumn == null || policyColumn == 0) {
                unavailableReason = "测试库缺少 task_run_recoveries.policy，请先应用"
                        + " 2026-12-02_task_run_recoveries_policy.sql";
                dbAvailable = false;
                return;
            }
            pythonClient = new RecordingPythonClient();
            ports = new JdbcRecoveryEligibilityPorts(jdbc, pythonClient);
            dbAvailable = true;
        } catch (RuntimeException e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        taskId = 8_900_000_000L + Math.abs(System.nanoTime() % 100_000_000L);
        sourceRunId = UUID.randomUUID().toString();
        activeRunId = UUID.randomUUID().toString();
        pythonClient.view = new RecoveryCheckpointView(taskId, sourceRunId, "waiting_input",
                1, "waiting_input", false, false);

        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status, is_deleted)"
                        + " VALUES (?, ?, ?, ?, 'h3-02-ports', 'x', 'text', 'plan', '/tmp',"
                        + " 'waiting_input', 0)",
                taskId, "h3-02-" + taskId, USER_ID, AGENT_ID);
        insertRun(sourceRunId, 1, "ended", "completed");
        insertRun(activeRunId, 2, "running", null);
        jdbc.update("INSERT INTO task_mandates (task_id, user_id, agent_id, origin, scope_json,"
                        + " policy_version, revoked_at) VALUES (?, ?, ?, 'user',"
                        + " '{\"workspace_path\":\"/tmp\",\"allowed_tools\":[]}', 'p5-v1', NULL)",
                taskId, USER_ID, AGENT_ID);
    }

    @AfterEach
    void cleanup() {
        if (!dbAvailable) {
            return;
        }
        jdbc.update("DELETE FROM task_run_recoveries WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    @Test
    @DisplayName("loadTask：status/user/agent/is_deleted/updated_at 真实投影；软删可见")
    void loadTaskAndSoftDelete() {
        TaskSnapshot task = ports.loadTask(taskId);
        assertNotNull(task);
        assertEquals(taskId, task.taskId());
        assertEquals("waiting_input", task.status());
        assertEquals(USER_ID, task.userId());
        assertEquals(AGENT_ID, task.agentId());
        assertFalse(task.deleted());
        assertNotNull(task.updatedAt());

        jdbc.update("UPDATE tasks SET is_deleted = 1 WHERE id = ?", taskId);
        assertTrue(ports.loadTask(taskId).deleted(), "软删任务必须显式 deleted=true");
        assertNull(ports.loadTask(taskId + 1), "不存在返回 null");
    }

    @Test
    @DisplayName("listRuns：只取该 task 的 pending/running/ended")
    void listRunsScopedToTask() {
        List<RunSnapshot> runs = ports.listRuns(taskId);
        assertEquals(2, runs.size());
        assertEquals(sourceRunId, runs.get(0).runId());
        assertEquals("ended", runs.get(0).state());
        assertEquals("completed", runs.get(0).endedReason());
        assertNotNull(runs.get(0).endedAt());
        assertEquals(activeRunId, runs.get(1).runId());
        assertEquals("running", runs.get(1).state());
        assertTrue(ports.listRuns(taskId + 1).isEmpty());
    }

    @Test
    @DisplayName("loadMandate：active=revoked_at IS NULL；撤销后 active=false")
    void loadMandateActiveFlag() {
        MandateSnapshot mandate = ports.loadMandate(taskId);
        assertNotNull(mandate);
        assertTrue(mandate.active());
        assertNull(mandate.revokedAt());

        jdbc.update("UPDATE task_mandates SET revoked_at = NOW() WHERE task_id = ?", taskId);
        MandateSnapshot revoked = ports.loadMandate(taskId);
        assertFalse(revoked.active());
        assertNotNull(revoked.revokedAt());
    }

    @Test
    @DisplayName("loadCheckpoint：run→task 反查后调用 HTTP 客户端；无 run 返回 null")
    void checkpointViaHttpClient() {
        CheckpointSnapshot checkpoint = ports.loadCheckpoint(sourceRunId);
        assertNotNull(checkpoint);
        assertEquals("waiting_input", checkpoint.state());
        assertEquals(1, checkpoint.interrupts());
        assertEquals(taskId, pythonClient.lastTaskId);
        assertEquals(sourceRunId, pythonClient.lastSourceRunId);

        pythonClient.view = null;
        assertNull(ports.loadCheckpoint(sourceRunId), "HTTP 404/null → fail-closed null");
        pythonClient.view = new RecoveryCheckpointView(taskId, sourceRunId, "waiting_input",
                1, "waiting_input", false, false);
        assertNull(ports.loadCheckpoint("not-a-run"), "未知 run 不得触网");
    }

    @Test
    @DisplayName("loadHistory：只统计 policy=waiting_input_rehang 的自动恢复")
    void historyOnlyCountsWaitingInputRehang() {
        insertRecovery(sourceRunId, UUID.randomUUID().toString(), "waiting_input",
                "waiting_input_rehang");
        String otherSource = UUID.randomUUID().toString();
        insertRecovery(otherSource, UUID.randomUUID().toString(), "waiting_input",
                "effect_resume");

        RecoveryHistory ownHistory = ports.loadHistory(taskId, sourceRunId, "waiting_input");
        assertNotNull(ownHistory);
        assertTrue(ownHistory.sameSourceAutoRecovered());
        assertEquals(1, ownHistory.sameReasonAutoRecoveries());

        RecoveryHistory otherHistory = ports.loadHistory(taskId, otherSource, "waiting_input");
        assertFalse(otherHistory.sameSourceAutoRecovered(), "非白名单策略不计入 sameSource");
        assertEquals(1, otherHistory.sameReasonAutoRecoveries());

        RecoveryHistory empty = ports.loadHistory(taskId, UUID.randomUUID().toString(),
                "clean_boundary");
        assertFalse(empty.sameSourceAutoRecovered());
        assertEquals(0, empty.sameReasonAutoRecoveries());
    }

    private void insertRun(String runId, int attemptNo, String state, String endedReason) {
        jdbc.update("INSERT INTO task_runs (run_id, task_id, attempt_no, state, ended_reason,"
                        + " ended_at) VALUES (?, ?, ?, ?, ?, ?)",
                runId, taskId, attemptNo, state, endedReason,
                "ended".equals(state) ? new java.sql.Timestamp(System.currentTimeMillis()) : null);
    }

    private void insertRecovery(String source, String target, String reason, String policy) {
        jdbc.update("INSERT INTO task_run_recoveries (recovery_id, task_id, user_id,"
                        + " source_run_id, target_run_id, reason, policy, status, dedup_key)"
                        + " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                UUID.randomUUID().toString(), taskId, USER_ID, source, target, reason, policy,
                UUID.randomUUID().toString().replace("-", "")
                        + UUID.randomUUID().toString().replace("-", ""));
    }
}