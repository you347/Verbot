package com.verbot.learning.dto;

/**
 * Python 学习适应运行时状态（LA-15 自动降级作业查询）。
 */
public class LearningRuntimeStateData {

    private boolean learningFeedbackEnabled;
    private String utilityRerankMode;
    private String hybridMode;

    public boolean isLearningFeedbackEnabled() { return learningFeedbackEnabled; }
    public void setLearningFeedbackEnabled(boolean learningFeedbackEnabled) {
        this.learningFeedbackEnabled = learningFeedbackEnabled;
    }
    public String getUtilityRerankMode() { return utilityRerankMode; }
    public void setUtilityRerankMode(String utilityRerankMode) { this.utilityRerankMode = utilityRerankMode; }
    public String getHybridMode() { return hybridMode; }
    public void setHybridMode(String hybridMode) { this.hybridMode = hybridMode; }
}
