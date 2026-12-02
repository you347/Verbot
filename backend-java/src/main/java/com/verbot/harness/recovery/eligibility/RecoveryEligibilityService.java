package com.verbot.harness.recovery.eligibility;

import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.CheckpointSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.MandateSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.RecoveryHistory;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.RunSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.SideEffectSnapshot;
import com.verbot.harness.recovery.eligibility.RecoveryEligibilityPorts.TaskSnapshot;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * waiting_input 干净边界恢复资格判定（H3-02 · Harness Phase 3 §8.3）。
 *
 * <p><b>纯评估器</b>：只读 {@link RecoveryEligibilityPorts} 快照并按固定顺序逐条判定；
 * 不执行恢复、不写 DB、不创建 {@code task_runs}、不调用 orchestrator/Controller。
 * 本类无状态、可重复调用；相同快照 + 相同入参必须得到相同 {@link RecoveryDecision}。</p>
 *
 * <p><b>判定顺序</b>（命中即拒绝，fail-closed）：</p>
 * <ol>
 *   <li>任务存在、未软删且 {@code status=waiting_input}；</li>
 *   <li>源 run 存在且属于该任务、{@code state=ended}；</li>
 *   <li>除源 run 外没有 pending/running 的 active run；</li>
 *   <li>Mandate 有效（未撤销）；</li>
 *   <li>checkpoint 恰好 1 个中断、图状态 waiting_input、边界 clean/waiting_input；</li>
 *   <li>无 unknown 工具、无未完成非幂等写；</li>
 *   <li>无 unknown/未终态 Job、无 unknown/未终态工具、无未消费审批（H3-04）；</li>
 *   <li>同一源 run 未自动恢复过，且同一原因自动恢复次数 &lt; 1；</li>
 *   <li>策略在 H3-02 白名单内（仅 {@value #POLICY_WAITING_INPUT_REHANG}）。</li>
 * </ol>
 *
 * <p>全部通过时返回 {@code allowed=true / reasonCode=ELIGIBLE}，<b>不生成 target_run_id</b>，
 * 执行层后续创建新的 attempt。</p>
 */
public class RecoveryEligibilityService {

    /** H3-02 唯一允许的恢复策略：保持 waiting_input 悬挂，仅重新挂起 plan/clarify。 */
    public static final String POLICY_WAITING_INPUT_REHANG = "waiting_input_rehang";

    /** 全部通过。 */
    public static final String ELIGIBLE = "ELIGIBLE";

    /** 任务不存在或已软删。 */
    public static final String TASK_NOT_FOUND = "TASK_NOT_FOUND";

    /** 任务不在 waiting_input。 */
    public static final String TASK_NOT_WAITING_INPUT = "TASK_NOT_WAITING_INPUT";

    /** 源 run 不存在或不属于该任务。 */
    public static final String SOURCE_RUN_NOT_FOUND = "SOURCE_RUN_NOT_FOUND";

    /** 源 run 尚未结束。 */
    public static final String SOURCE_RUN_NOT_ENDED = "SOURCE_RUN_NOT_ENDED";

    /** 除源 run 外仍有 pending/running run。 */
    public static final String ACTIVE_RUN_EXISTS = "ACTIVE_RUN_EXISTS";

    /** Mandate 缺失或已撤销。 */
    public static final String MANDATE_REVOKED = "MANDATE_REVOKED";

    /** checkpoint 中断数量不为 1。 */
    public static final String CHECKPOINT_NOT_SINGLE_INTERRUPT = "CHECKPOINT_NOT_SINGLE_INTERRUPT";

    /** checkpoint 缺失、图状态不是 waiting_input，或边界不是 clean/waiting_input。 */
    public static final String CHECKPOINT_DIRTY = "CHECKPOINT_DIRTY";

    /** 存在 unknown 工具终态或未完成的非幂等写。 */
    public static final String TOOLS_NOT_TERMINAL = "TOOLS_NOT_TERMINAL";

    /** 存在 unknown 状态的 Harness Job（副作用结果未知，禁止自动恢复）。 */
    public static final String UNKNOWN_JOB = "UNKNOWN_JOB";

    /** 存在未到终态的 Harness Job。 */
    public static final String JOB_NOT_TERMINAL = "JOB_NOT_TERMINAL";

    /** 存在未消费的高风险工具审批。 */
    public static final String PENDING_APPROVAL = "PENDING_APPROVAL";

    /** 无法读取副作用阻塞快照（fail-closed）。 */
    public static final String SIDE_EFFECTS_UNKNOWN = "SIDE_EFFECTS_UNKNOWN";

    /** 同一源 run 已恢复过，或同一原因自动恢复次数已达上限。 */
    public static final String RECOVERY_ALREADY_ATTEMPTED = "RECOVERY_ALREADY_ATTEMPTED";

    /** 策略不在 H3-02 白名单。 */
    public static final String POLICY_NOT_ALLOWED = "POLICY_NOT_ALLOWED";

    private static final String STATUS_WAITING_INPUT = "waiting_input";

    private static final Set<String> ACTIVE_RUN_STATES = Set.of("pending", "running");

    private static final Set<String> TASK_STATUSES = Set.of("created", "planning", "executing",
            "waiting_input", "done", "error", "retrying", "cancelled");

    private static final Set<String> RUN_STATES = Set.of("pending", "running", "ended");

    private static final Set<String> CHECKPOINT_STATES = Set.of("idle", "planning", "executing",
            "waiting_input", "running", "done", "error", "cancelled", "unknown");

    private static final Set<String> BOUNDARIES = Set.of(
            RecoveryEligibilityPorts.BOUNDARY_CLEAN,
            RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT,
            RecoveryEligibilityPorts.BOUNDARY_DIRTY,
            RecoveryEligibilityPorts.BOUNDARY_UNKNOWN);

    private static final Set<String> ALLOWED_POLICIES = Set.of(POLICY_WAITING_INPUT_REHANG);

    private static final Pattern RUN_ID = Pattern.compile(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$");

    private final RecoveryEligibilityPorts ports;

    public RecoveryEligibilityService(RecoveryEligibilityPorts ports) {
        this.ports = Objects.requireNonNull(ports, "ports");
    }

    /**
     * 评估一次自动恢复资格（无副作用）。
     *
     * @param taskId      任务 ID（&lt;=0 视为不存在）
     * @param sourceRunId 被恢复的源 run（{@code task_runs.run_id}）
     * @param reason      恢复原因（用于「每类失败最多 1 次」计数；可为 null）
     * @param policy      请求的恢复策略；H3-02 仅允许 {@value #POLICY_WAITING_INPUT_REHANG}
     * @return 判定结果（evidence 已脱敏）
     */
    public RecoveryDecision evaluate(long taskId, String sourceRunId, String reason, String policy) {
        String policyCode = trimToNull(policy);
        Map<String, Object> evidence = new LinkedHashMap<>();

        // 1. 任务存在、未软删、waiting_input
        if (taskId <= 0) {
            return RecoveryDecision.deny(TASK_NOT_FOUND, policyCode, evidence);
        }
        TaskSnapshot task = ports.loadTask(taskId);
        if (task == null || task.deleted()) {
            return RecoveryDecision.deny(TASK_NOT_FOUND, policyCode, evidence);
        }
        evidence.put("taskStatus", safeEnum(task.status(), TASK_STATUSES));
        if (!STATUS_WAITING_INPUT.equals(task.status())) {
            return RecoveryDecision.deny(TASK_NOT_WAITING_INPUT, policyCode, evidence);
        }

        // 2. 源 run 存在且属于该任务，且已 ended
        String requestedRunId = trimToNull(sourceRunId);
        if (requestedRunId == null) {
            return RecoveryDecision.deny(SOURCE_RUN_NOT_FOUND, policyCode, evidence);
        }
        List<RunSnapshot> runs = ports.listRuns(taskId);
        if (runs == null) {
            runs = List.of();
        }
        RunSnapshot sourceRun = findRun(runs, requestedRunId);
        if (sourceRun == null) {
            return RecoveryDecision.deny(SOURCE_RUN_NOT_FOUND, policyCode, evidence);
        }
        String sourceRunKey = sourceRun.runId() == null ? requestedRunId : sourceRun.runId();
        evidence.put("sourceRunId", safeRunId(sourceRunKey));
        evidence.put("sourceRunState", safeEnum(sourceRun.state(), RUN_STATES));
        if (!RecoveryEligibilityPorts.RUN_ENDED.equals(sourceRun.state())) {
            return RecoveryDecision.deny(SOURCE_RUN_NOT_ENDED, policyCode, evidence);
        }

        // 3. 除源 run 外没有 active run
        int activeRunCount = 0;
        for (RunSnapshot run : runs) {
            if (run == null || isSameRun(run, sourceRunKey)) {
                continue;
            }
            if (ACTIVE_RUN_STATES.contains(run.state())) {
                activeRunCount++;
            }
        }
        evidence.put("activeRunCount", activeRunCount);
        if (activeRunCount > 0) {
            return RecoveryDecision.deny(ACTIVE_RUN_EXISTS, policyCode, evidence);
        }

        // 4. Mandate 有效
        MandateSnapshot mandate = ports.loadMandate(taskId);
        boolean mandateActive = mandate != null && mandate.active() && mandate.revokedAt() == null;
        evidence.put("mandateActive", mandateActive);
        if (!mandateActive) {
            return RecoveryDecision.deny(MANDATE_REVOKED, policyCode, evidence);
        }

        // 5. checkpoint：恰 1 个中断、waiting_input、clean/waiting_input 边界
        CheckpointSnapshot checkpoint = ports.loadCheckpoint(sourceRunKey);
        if (checkpoint == null) {
            evidence.put("checkpointPresent", false);
            return RecoveryDecision.deny(CHECKPOINT_DIRTY, policyCode, evidence);
        }
        evidence.put("checkpointPresent", true);
        evidence.put("checkpointState", safeEnum(checkpoint.state(), CHECKPOINT_STATES));
        evidence.put("interrupts", checkpoint.interrupts());
        evidence.put("boundary", safeEnum(checkpoint.boundary(), BOUNDARIES));
        if (checkpoint.interrupts() != 1) {
            return RecoveryDecision.deny(CHECKPOINT_NOT_SINGLE_INTERRUPT, policyCode, evidence);
        }
        boolean boundaryAllowed = RecoveryEligibilityPorts.BOUNDARY_CLEAN.equals(checkpoint.boundary())
                || RecoveryEligibilityPorts.BOUNDARY_WAITING_INPUT.equals(checkpoint.boundary());
        if (!STATUS_WAITING_INPUT.equals(checkpoint.state()) || !boundaryAllowed) {
            return RecoveryDecision.deny(CHECKPOINT_DIRTY, policyCode, evidence);
        }

        // 6. 工具必须全部有明确终态，且没有未完成非幂等写
        evidence.put("unknownTool", checkpoint.unknownTool());
        evidence.put("unfinishedNonIdempotentWrite", checkpoint.unfinishedNonIdempotentWrite());
        if (checkpoint.unknownTool() || checkpoint.unfinishedNonIdempotentWrite()) {
            return RecoveryDecision.deny(TOOLS_NOT_TERMINAL, policyCode, evidence);
        }

        // 7. 副作用阻塞（H3-04）：unknown/未终态 Job、unknown/未终态工具、未消费审批
        SideEffectSnapshot side = ports.loadSideEffects(taskId);
        if (side == null) {
            evidence.put("sideEffectsKnown", false);
            return RecoveryDecision.deny(SIDE_EFFECTS_UNKNOWN, policyCode, evidence);
        }
        evidence.put("sideEffectsKnown", true);
        evidence.put("unknownJobs", side.unknownJobs());
        evidence.put("nonTerminalJobs", side.nonTerminalJobs());
        evidence.put("unknownTools", side.unknownTools());
        evidence.put("nonTerminalTools", side.nonTerminalTools());
        evidence.put("pendingApprovals", side.pendingApprovals());
        if (side.unknownJobs() > 0) {
            return RecoveryDecision.deny(UNKNOWN_JOB, policyCode, evidence);
        }
        if (side.nonTerminalJobs() > 0) {
            return RecoveryDecision.deny(JOB_NOT_TERMINAL, policyCode, evidence);
        }
        if (side.unknownTools() > 0 || side.nonTerminalTools() > 0) {
            return RecoveryDecision.deny(TOOLS_NOT_TERMINAL, policyCode, evidence);
        }
        if (side.pendingApprovals() > 0) {
            return RecoveryDecision.deny(PENDING_APPROVAL, policyCode, evidence);
        }

        // 8. 自动恢复配额：同一源 run 最多 1 次，同一失败类型最多 1 次
        String reasonCode = reason == null ? "" : reason.trim();
        RecoveryHistory history = ports.loadHistory(taskId, sourceRunKey, reasonCode);
        if (history == null) {
            // 无法证明「未恢复过」时 fail-closed，避免无限自动重试。
            evidence.put("historyKnown", false);
            return RecoveryDecision.deny(RECOVERY_ALREADY_ATTEMPTED, policyCode, evidence);
        }
        boolean sameSource = history.sameSourceAutoRecovered();
        int sameReason = Math.max(0, history.sameReasonAutoRecoveries());
        evidence.put("sameSourceAutoRecovered", sameSource);
        evidence.put("sameReasonAutoRecoveries", sameReason);
        if (sameSource || sameReason >= 1) {
            return RecoveryDecision.deny(RECOVERY_ALREADY_ATTEMPTED, policyCode, evidence);
        }

        // 9. 策略白名单（H3-02 只允许 waiting_input_rehang）
        if (policyCode == null || !ALLOWED_POLICIES.contains(policyCode)) {
            return RecoveryDecision.deny(POLICY_NOT_ALLOWED, policyCode, evidence);
        }
        return RecoveryDecision.allow(POLICY_WAITING_INPUT_REHANG, evidence);
    }

    private static RunSnapshot findRun(List<RunSnapshot> runs, String runId) {
        for (RunSnapshot run : runs) {
            if (isSameRun(run, runId)) {
                return run;
            }
        }
        return null;
    }

    private static boolean isSameRun(RunSnapshot run, String runId) {
        return run != null && run.runId() != null && run.runId().equalsIgnoreCase(runId);
    }

    /**
     * evidence 枚举脱敏：只保留短白名单值，其余统一折叠为 {@code other}。
     *
     * <p>防止误把正文/参数/密钥塞进 status/boundary 等字段后经 evidence 泄漏。</p>
     */
    private static String safeEnum(String value, Set<String> allowed) {
        if (value == null) {
            return "unknown";
        }
        return allowed.contains(value) ? value : "other";
    }

    /** evidence run_id 脱敏：只保留 UUID 形态，其余折叠为 {@code invalid}。 */
    private static String safeRunId(String runId) {
        if (runId == null) {
            return "unknown";
        }
        return RUN_ID.matcher(runId).matches() ? runId : "invalid";
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}