package com.verbot.learning.dto;

import java.time.LocalDateTime;

/**
 * 学习适应运行时指标（LA-2 / LA-10；GET /api/v1/learning/metrics）。
 */
public class LearningMetricsData {

    private String window;
    private LocalDateTime since;
    private LocalDateTime generatedAt;

    private long totalTasks;
    private long completedTasks;
    private double completionRate;
    private double reworkRate;
    private double interventionRate;
    private long fakeCompletionCount;

    private long memoryFeedbackCount;
    private double memoryRecallUsefulRate;
    private double memoryContradictionRate;

    private long skillDraftTotal;
    private long skillDraftApproved;
    private double skillDraftAdoptionRate;

    private long totalTokens;
    private long reflectionTokens;
    private double reflectionCostRatio;

    public String getWindow() { return window; }
    public void setWindow(String window) { this.window = window; }
    public LocalDateTime getSince() { return since; }
    public void setSince(LocalDateTime since) { this.since = since; }
    public LocalDateTime getGeneratedAt() { return generatedAt; }
    public void setGeneratedAt(LocalDateTime generatedAt) { this.generatedAt = generatedAt; }
    public long getTotalTasks() { return totalTasks; }
    public void setTotalTasks(long totalTasks) { this.totalTasks = totalTasks; }
    public long getCompletedTasks() { return completedTasks; }
    public void setCompletedTasks(long completedTasks) { this.completedTasks = completedTasks; }
    public double getCompletionRate() { return completionRate; }
    public void setCompletionRate(double completionRate) { this.completionRate = completionRate; }
    public double getReworkRate() { return reworkRate; }
    public void setReworkRate(double reworkRate) { this.reworkRate = reworkRate; }
    public double getInterventionRate() { return interventionRate; }
    public void setInterventionRate(double interventionRate) { this.interventionRate = interventionRate; }
    public long getFakeCompletionCount() { return fakeCompletionCount; }
    public void setFakeCompletionCount(long fakeCompletionCount) { this.fakeCompletionCount = fakeCompletionCount; }
    public long getMemoryFeedbackCount() { return memoryFeedbackCount; }
    public void setMemoryFeedbackCount(long memoryFeedbackCount) { this.memoryFeedbackCount = memoryFeedbackCount; }
    public double getMemoryRecallUsefulRate() { return memoryRecallUsefulRate; }
    public void setMemoryRecallUsefulRate(double memoryRecallUsefulRate) { this.memoryRecallUsefulRate = memoryRecallUsefulRate; }
    public double getMemoryContradictionRate() { return memoryContradictionRate; }
    public void setMemoryContradictionRate(double memoryContradictionRate) { this.memoryContradictionRate = memoryContradictionRate; }
    public long getSkillDraftTotal() { return skillDraftTotal; }
    public void setSkillDraftTotal(long skillDraftTotal) { this.skillDraftTotal = skillDraftTotal; }
    public long getSkillDraftApproved() { return skillDraftApproved; }
    public void setSkillDraftApproved(long skillDraftApproved) { this.skillDraftApproved = skillDraftApproved; }
    public double getSkillDraftAdoptionRate() { return skillDraftAdoptionRate; }
    public void setSkillDraftAdoptionRate(double skillDraftAdoptionRate) { this.skillDraftAdoptionRate = skillDraftAdoptionRate; }
    public long getTotalTokens() { return totalTokens; }
    public void setTotalTokens(long totalTokens) { this.totalTokens = totalTokens; }
    public long getReflectionTokens() { return reflectionTokens; }
    public void setReflectionTokens(long reflectionTokens) { this.reflectionTokens = reflectionTokens; }
    public double getReflectionCostRatio() { return reflectionCostRatio; }
    public void setReflectionCostRatio(double reflectionCostRatio) { this.reflectionCostRatio = reflectionCostRatio; }
}
