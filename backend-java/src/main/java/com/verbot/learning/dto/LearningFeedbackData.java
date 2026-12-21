package com.verbot.learning.dto;

import java.util.ArrayList;
import java.util.List;

/**
 * 记忆学习反馈处理结果（LA-1）。
 */
public class LearningFeedbackData {

    /** 实际应用 delta 的条数（重复项幂等忽略，不重复计入）。 */
    private int applied;

    /** 按项拒绝原因。 */
    private List<LearningFeedbackRejectedItem> rejected = new ArrayList<>();

    public LearningFeedbackData() {
    }

    public LearningFeedbackData(int applied, List<LearningFeedbackRejectedItem> rejected) {
        this.applied = applied;
        this.rejected = rejected == null ? new ArrayList<>() : rejected;
    }

    public int getApplied() {
        return applied;
    }

    public void setApplied(int applied) {
        this.applied = applied;
    }

    public List<LearningFeedbackRejectedItem> getRejected() {
        return rejected;
    }

    public void setRejected(List<LearningFeedbackRejectedItem> rejected) {
        this.rejected = rejected == null ? new ArrayList<>() : rejected;
    }
}
