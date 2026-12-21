package com.verbot.learning.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.learning.dto.LearningMetricsData;
import com.verbot.learning.repository.LearningMetricsRepository;

import org.springframework.stereotype.Service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.LocalDateTime;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 学习适应运行时指标聚合（LA-2 / LA-10，§6.6）。
 *
 * <p>口径：completion/rework/intervention/fake_completion 与 product_eval 对齐；
 * memory_recall_useful_rate = (task_reused_success + explicit_positive) / 全部反馈行；
 * memory_contradiction_rate = (explicit_negative + user_correction + memory_edited + memory_rejected)
 * / 全部反馈行；skill_draft_adoption_rate = approved / total；reflection_cost_ratio =
 * 有成功 Reflect 的任务 token / 全部 token（近似口径，因 llm_usage 无 prompt_id 列）。</p>
 */
@Service
public class LearningMetricsService {

    private static final Pattern WINDOW_PATTERN = Pattern.compile("^(\\d{1,4})([dhm])$");
    private static final int MAX_WINDOW_DAYS = 90;

    private final LearningMetricsRepository repository;

    public LearningMetricsService(LearningMetricsRepository repository) {
        this.repository = repository;
    }

    /** 解析窗口（如 7d / 24h / 60m）；非法/超上限抛 40001。 */
    public LocalDateTime parseSince(String window, LocalDateTime now) {
        String text = window == null ? "" : window.trim().toLowerCase();
        Matcher matcher = WINDOW_PATTERN.matcher(text);
        if (!matcher.matches()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "window 格式非法（示例：7d/24h/60m）");
        }
        long amount;
        try {
            amount = Long.parseLong(matcher.group(1));
        } catch (NumberFormatException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "window 数值非法");
        }
        if (amount <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "window 必须大于 0");
        }
        String unit = matcher.group(2);
        LocalDateTime since;
        if ("d".equals(unit)) {
            if (amount > MAX_WINDOW_DAYS) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "window 最多 " + MAX_WINDOW_DAYS + " 天");
            }
            since = now.minusDays(amount);
        } else if ("h".equals(unit)) {
            if (amount > MAX_WINDOW_DAYS * 24L) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "window 最多 " + MAX_WINDOW_DAYS + " 天");
            }
            since = now.minusHours(amount);
        } else {
            if (amount > MAX_WINDOW_DAYS * 24L * 60L) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "window 最多 " + MAX_WINDOW_DAYS + " 天");
            }
            since = now.minusMinutes(amount);
        }
        return since;
    }

    public LearningMetricsData metrics(long userId, String window) {
        if (userId <= 0) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
        LocalDateTime now = LocalDateTime.now();
        String normalizedWindow = window == null || window.isBlank() ? "7d" : window.trim().toLowerCase();
        LocalDateTime since = parseSince(normalizedWindow, now);

        LearningMetricsRepository.TaskStats tasks = repository.taskStats(userId, since);
        LearningMetricsRepository.FeedbackStats feedback = repository.feedbackStats(userId, since);
        LearningMetricsRepository.SkillDraftStats drafts = repository.skillDraftStats(userId, since);
        LearningMetricsRepository.TokenStats tokens = repository.tokenStats(userId, since);

        LearningMetricsData data = new LearningMetricsData();
        data.setWindow(normalizedWindow);
        data.setSince(since);
        data.setGeneratedAt(now);
        data.setTotalTasks(tasks.total());
        data.setCompletedTasks(tasks.completed());
        data.setCompletionRate(ratio(tasks.completed(), tasks.total()));
        data.setReworkRate(ratio(tasks.reworked(), tasks.total()));
        data.setInterventionRate(ratio(tasks.intervened(), tasks.total()));
        data.setFakeCompletionCount(tasks.fakeCompletion());
        data.setMemoryFeedbackCount(feedback.total());
        data.setMemoryRecallUsefulRate(ratio(feedback.useful(), feedback.total()));
        data.setMemoryContradictionRate(ratio(feedback.contradiction(), feedback.total()));
        data.setSkillDraftTotal(drafts.total());
        data.setSkillDraftApproved(drafts.approved());
        data.setSkillDraftAdoptionRate(ratio(drafts.approved(), drafts.total()));
        data.setTotalTokens(tokens.totalTokens());
        data.setReflectionTokens(tokens.reflectionTokens());
        data.setReflectionCostRatio(ratio(tokens.reflectionTokens(), tokens.totalTokens()));
        return data;
    }

    private static double ratio(long numerator, long denominator) {
        if (denominator <= 0) {
            return 0.0;
        }
        return BigDecimal.valueOf(numerator)
                .divide(BigDecimal.valueOf(denominator), 4, RoundingMode.HALF_UP)
                .doubleValue();
    }
}
