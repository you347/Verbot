package com.verbot.autonomy.goal.achieved;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * P2-01 自动达成 evaluator 纯函数单测：只依据结构化证据，模型自述/缺证据一律拒绝。
 */
class GoalAchievedEvaluatorTest {

    private static final LocalDateTime NOW = LocalDateTime.of(2026, 12, 2, 10, 0);

    private static final long GOAL = 10L;

    private static final long TASK = 55L;

    private static final String RUN = "r-1";

    private final GoalAchievedEvaluator evaluator = new GoalAchievedEvaluator();

    private final GoalAchievedEvaluator.Settings settings =
            GoalAchievedEvaluator.Settings.defaults();

    @Test
    @DisplayName("全部结构化证据成立 → achieved")
    void allEvidencePasses() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(goal("active", "生成可验证交付物"),
                run("ended", "completed", "已生成交付物并写入 outputs"), RUN, NOW, settings);

        assertTrue(verdict.achieved());
        assertEquals("achieved", verdict.reason());
        assertEquals(RUN, verdict.runId());
    }

    @Test
    @DisplayName("目标不是 active（paused/achieved/abandoned）→ goal_not_active，终态不覆盖")
    void nonActiveGoalIsRejected() {
        for (String status : new String[]{"paused", "achieved", "abandoned"}) {
            GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                    goal(status, "生成可验证交付物"),
                    run("ended", "completed", "报告"), RUN, NOW, settings);

            assertFalse(verdict.achieved(), status);
            assertEquals("goal_not_active", verdict.reason(), status);
        }
    }

    @Test
    @DisplayName("目标不存在 → goal_not_found")
    void missingGoalIsRejected() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                null, run("ended", "completed", "报告"), RUN, NOW, settings);

        assertFalse(verdict.achieved());
        assertEquals("goal_not_found", verdict.reason());
    }

    @Test
    @DisplayName("目标已过期 → goal_expired")
    void expiredGoalIsRejected() {
        GoalAchievedEvaluator.GoalEvidence goal = new GoalAchievedEvaluator.GoalEvidence(
                GOAL, 7L, "active", "生成可验证交付物", TASK, NOW.minusMinutes(1));

        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(goal,
                run("ended", "completed", "报告"), RUN, NOW, settings);

        assertEquals("goal_expired", verdict.reason());
    }

    @Test
    @DisplayName("缺成功标准（null/空白）→ success_criteria_missing")
    void missingSuccessCriteriaIsRejected() {
        for (String criteria : new String[]{null, "", "   "}) {
            GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                    goal("active", criteria),
                    run("ended", "completed", "报告"), RUN, NOW, settings);

            assertFalse(verdict.achieved());
            assertEquals("success_criteria_missing", verdict.reason());
        }
    }

    @Test
    @DisplayName("缺报告（null/空白/短于最小字符数）→ report_missing")
    void missingReportIsRejected() {
        for (String report : new String[]{null, "", "   "}) {
            GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                    goal("active", "生成可验证交付物"),
                    run("ended", "completed", report), RUN, NOW, settings);

            assertFalse(verdict.achieved());
            assertEquals("report_missing", verdict.reason());
        }

        GoalAchievedEvaluator.Verdict tooShort = evaluator.evaluate(
                goal("active", "生成可验证交付物"),
                run("ended", "completed", "ok"), RUN, NOW,
                new GoalAchievedEvaluator.Settings(5, 120));
        assertEquals("report_missing", tooShort.reason());
    }

    @Test
    @DisplayName("任务没有 run → run_missing")
    void missingRunIsRejected() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                goal("active", "生成可验证交付物"), null, RUN, NOW, settings);

        assertFalse(verdict.achieved());
        assertEquals("run_missing", verdict.reason());
    }

    @Test
    @DisplayName("扫描到的 run 不是最新 attempt → run_not_latest")
    void staleAttemptIsRejected() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                goal("active", "生成可验证交付物"),
                run("ended", "completed", "报告"), "r-old", NOW, settings);

        assertFalse(verdict.achieved());
        assertEquals("run_not_latest", verdict.reason());
    }

    @Test
    @DisplayName("run 的 goal_id 与目标不符 → run_goal_mismatch")
    void runGoalMismatchIsRejected() {
        GoalAchievedEvaluator.RunEvidence run = new GoalAchievedEvaluator.RunEvidence(
                RUN, TASK, 99L, 1, "ended", "completed", "done", "报告", NOW.minusMinutes(1));

        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                goal("active", "生成可验证交付物"), run, RUN, NOW, settings);

        assertEquals("run_goal_mismatch", verdict.reason());
    }

    @Test
    @DisplayName("目标 current_task_id 指向别的任务 → task_not_associated")
    void otherTaskIsRejected() {
        GoalAchievedEvaluator.GoalEvidence goal = new GoalAchievedEvaluator.GoalEvidence(
                GOAL, 7L, "active", "生成可验证交付物", TASK + 1, null);

        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(goal,
                run("ended", "completed", "报告"), RUN, NOW, settings);

        assertEquals("task_not_associated", verdict.reason());
    }

    @Test
    @DisplayName("run 仍 pending/running → run_not_ended")
    void runningRunIsRejected() {
        for (String state : new String[]{"pending", "running"}) {
            GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                    goal("active", "生成可验证交付物"),
                    run(state, null, "报告"), RUN, NOW, settings);

            assertFalse(verdict.achieved(), state);
            assertEquals("run_not_ended", verdict.reason(), state);
        }
    }

    @Test
    @DisplayName("run 的 ended_reason 不是 completed（error/cancelled）→ run_not_completed")
    void failedOrCancelledRunIsRejected() {
        for (String reason : new String[]{"error", "cancelled", "restarted", null}) {
            GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                    goal("active", "生成可验证交付物"),
                    run("ended", reason, "我已完成目标（模型自述）"), RUN, NOW, settings);

            assertFalse(verdict.achieved(), String.valueOf(reason));
            assertEquals("run_not_completed", verdict.reason(), String.valueOf(reason));
        }
    }

    @Test
    @DisplayName("模型自述文本不能替代结构化证据：run 未完成时即便 summary 声称完成也拒绝")
    void modelNarrativeCannotAchieve() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                goal("active", "生成可验证交付物"),
                run("ended", "error", "模型声称：目标已经全部完成，无需再执行。"),
                RUN, NOW, settings);

        assertFalse(verdict.achieved());
        assertEquals("run_not_completed", verdict.reason());
    }

    @Test
    @DisplayName("run 结束时间超过新鲜度上限 → run_stale")
    void staleRunIsRejected() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                goal("active", "生成可验证交付物"),
                run("ended", "completed", "报告", NOW.minusMinutes(121)),
                RUN, NOW, new GoalAchievedEvaluator.Settings(1, 120));

        assertFalse(verdict.achieved());
        assertEquals("run_stale", verdict.reason());
    }

    @Test
    @DisplayName("run 缺结束时间 → run_time_missing（不猜测新鲜度）")
    void missingEndedAtIsRejected() {
        GoalAchievedEvaluator.Verdict verdict = evaluator.evaluate(
                goal("active", "生成可验证交付物"),
                run("ended", "completed", "报告", null), RUN, NOW, settings);

        assertEquals("run_time_missing", verdict.reason());
    }

    @Test
    @DisplayName("阈值配置守卫：非法阈值回退到 ≥1")
    void settingsAreGuarded() {
        GoalAchievedEvaluator.Settings guarded = new GoalAchievedEvaluator.Settings(0, -5);

        assertEquals(1, guarded.minReportChars());
        assertEquals(1, guarded.maxRunAgeMinutes());
    }

    private static GoalAchievedEvaluator.GoalEvidence goal(String status, String criteria) {
        return new GoalAchievedEvaluator.GoalEvidence(GOAL, 7L, status, criteria, TASK, null);
    }

    private static GoalAchievedEvaluator.RunEvidence run(String state, String endedReason,
                                                         String report) {
        return run(state, endedReason, report, NOW.minusMinutes(5));
    }

    private static GoalAchievedEvaluator.RunEvidence run(String state, String endedReason,
                                                         String report, LocalDateTime endedAt) {
        return new GoalAchievedEvaluator.RunEvidence(
                RUN, TASK, GOAL, 1, state, endedReason, "done", report, endedAt);
    }
}