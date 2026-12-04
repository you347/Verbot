package com.verbot.autonomy.goal.achieved;

import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.time.LocalDateTime;

/**
 * P2-01 自动目标达成 evaluator（纯函数，无 Spring/DB 依赖）。
 *
 * <p><b>只依据结构化证据</b>：判定输入全部来自数据库列
 * （{@code agent_goals.success_criteria/status/expires_at/current_task_id} 与
 * {@code task_runs.state/ended_reason/report_summary/ended_at/goal_id}）。
 * evaluator <b>不接受</b>聊天正文、inbox payload 摘要或任何“模型说完成了”的文本，
 * 因此模型自述无法单独触发达成。</p>
 *
 * <p><b>判定顺序</b>（任一不满足即拒绝，reason 为稳定短码）：</p>
 * <ol>
 *   <li>{@code goal_not_found}：目标不存在；</li>
 *   <li>{@code goal_not_active}：目标不是 active（paused/achieved/abandoned 一律不写）；</li>
 *   <li>{@code goal_expired}：目标已过期；</li>
 *   <li>{@code success_criteria_missing}：目标没有成功标准/验收线索；</li>
 *   <li>{@code run_missing}：目标关联任务没有 run；</li>
 *   <li>{@code run_not_latest}：扫描到的 run 不是最新 attempt；</li>
 *   <li>{@code run_goal_mismatch}：run 的 goal_id 与目标不符；</li>
 *   <li>{@code task_not_associated}：目标 current_task_id 指向别的任务；</li>
 *   <li>{@code run_not_ended}：run 仍是 pending/running；</li>
 *   <li>{@code run_not_completed}：ended_reason 不是 completed（error/cancelled/restarted 等）；</li>
 *   <li>{@code run_time_missing}/{@code run_stale}：run 缺结束时间或超过新鲜度上限；</li>
 *   <li>{@code report_missing}：结果摘要缺失或短于最小字符数；</li>
 *   <li>{@code achieved}：全部通过。</li>
 * </ol>
 *
 * <p>顺序设计：先排除“不该写”的目标状态，再排除证据不成立；报告检查放最后，
 * 便于日志区分“任务没完成”和“完成了但没有结构化报告”。</p>
 */
@Component
public final class GoalAchievedEvaluator {

    /** 结果摘要最小字符数默认值：trim 后非空即可。 */
    public static final int DEFAULT_MIN_REPORT_CHARS = 1;

    /** run 新鲜度默认上限（分钟）。 */
    public static final int DEFAULT_MAX_RUN_AGE_MINUTES = 120;

    public static final String REASON_ACHIEVED = "achieved";

    /** 判定配置（来自 {@code verbot.autonomy.goal.achieved-evaluator.*}）。 */
    public record Settings(int minReportChars, int maxRunAgeMinutes) {

        public Settings {
            minReportChars = Math.max(1, minReportChars);
            maxRunAgeMinutes = Math.max(1, maxRunAgeMinutes);
        }

        public static Settings defaults() {
            return new Settings(DEFAULT_MIN_REPORT_CHARS, DEFAULT_MAX_RUN_AGE_MINUTES);
        }
    }

    /** 目标侧结构化证据（只取判定需要的列）。 */
    public record GoalEvidence(Long goalId, Long userId, String status, String successCriteria,
                               Long currentTaskId, LocalDateTime expiresAt) {
    }

    /** run 侧结构化证据（{@code task_runs} 一行）。 */
    public record RunEvidence(String runId, Long taskId, Long goalId, Integer attemptNo,
                              String state, String endedReason, String reportStatus,
                              String reportSummary, LocalDateTime endedAt) {
    }

    /** 判定结果；{@code reason} 恒非空，{@code ACHIEVED}/String 短码便于日志与测试断言。 */
    public record Verdict(boolean achieved, String reason, String runId) {

        static Verdict reject(String reason, String runId) {
            return new Verdict(false, reason, runId);
        }
    }

    /**
     * 对单个目标 + 其最新 run 做达成判定。
     *
     * @param goal          目标证据（可空 → goal_not_found）
     * @param run           扫描来源 run（可空 → run_missing）
     * @param scannedRunId  扫描行携带的 run_id（必须等于最新 attempt，否则陈旧）
     * @param now           判定时钟（可注入，便于测试）
     * @param settings      阈值/新鲜度配置
     */
    public Verdict evaluate(GoalEvidence goal, RunEvidence run, String scannedRunId,
                            LocalDateTime now, Settings settings) {
        Settings effective = settings == null ? Settings.defaults() : settings;
        LocalDateTime evaluatedAt = now == null ? LocalDateTime.now() : now;
        String runId = run == null ? trimToNull(scannedRunId) : trimToNull(run.runId());

        if (goal == null) {
            return Verdict.reject("goal_not_found", runId);
        }
        if (!"active".equalsIgnoreCase(trimToNull(goal.status()))) {
            // paused / achieved / abandoned 都不自动写；终态不覆盖
            return Verdict.reject("goal_not_active", runId);
        }
        if (goal.expiresAt() != null && !goal.expiresAt().isAfter(evaluatedAt)) {
            return Verdict.reject("goal_expired", runId);
        }
        if (!StringUtils.hasText(goal.successCriteria())) {
            // 没有验收线索时，“完成”无法被验证
            return Verdict.reject("success_criteria_missing", runId);
        }
        if (run == null) {
            return Verdict.reject("run_missing", runId);
        }
        String latestRunId = trimToNull(run.runId());
        String scanned = trimToNull(scannedRunId);
        if (latestRunId == null || (scanned != null && !scanned.equals(latestRunId))) {
            // 扫描到的是历史 attempt（或 run_id 缺失）：视为陈旧
            return Verdict.reject("run_not_latest", runId);
        }
        if (goal.goalId() == null || !goal.goalId().equals(run.goalId())) {
            return Verdict.reject("run_goal_mismatch", runId);
        }
        if (goal.currentTaskId() != null && !goal.currentTaskId().equals(run.taskId())) {
            return Verdict.reject("task_not_associated", runId);
        }
        if (!"ended".equalsIgnoreCase(trimToNull(run.state()))) {
            // pending/running 不是完成证据
            return Verdict.reject("run_not_ended", runId);
        }
        if (!"completed".equalsIgnoreCase(trimToNull(run.endedReason()))) {
            return Verdict.reject("run_not_completed", runId);
        }
        if (run.endedAt() == null) {
            return Verdict.reject("run_time_missing", runId);
        }
        if (run.endedAt().isBefore(evaluatedAt.minusMinutes(effective.maxRunAgeMinutes()))) {
            return Verdict.reject("run_stale", runId);
        }

        String report = trimToNull(run.reportSummary());
        if (report == null || report.length() < effective.minReportChars()) {
            return Verdict.reject("report_missing", runId);
        }
        return new Verdict(true, REASON_ACHIEVED, latestRunId);
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}