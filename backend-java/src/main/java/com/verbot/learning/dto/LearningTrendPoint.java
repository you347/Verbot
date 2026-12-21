package com.verbot.learning.dto;

import java.time.LocalDate;

/**
 * 长期指标看板单日数据点（LA-15，GET /api/v1/learning/metrics/trends）。
 */
public class LearningTrendPoint {

    private LocalDate date;
    private long totalTasks;
    private long completedTasks;
    private double completionRate;
    private double reworkRate;
    private double interventionRate;
    private long feedbackTotal;
    private double memoryRecallUsefulRate;
    private double memoryContradictionRate;

    public LocalDate getDate() { return date; }
    public void setDate(LocalDate date) { this.date = date; }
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
    public long getFeedbackTotal() { return feedbackTotal; }
    public void setFeedbackTotal(long feedbackTotal) { this.feedbackTotal = feedbackTotal; }
    public double getMemoryRecallUsefulRate() { return memoryRecallUsefulRate; }
    public void setMemoryRecallUsefulRate(double memoryRecallUsefulRate) {
        this.memoryRecallUsefulRate = memoryRecallUsefulRate;
    }
    public double getMemoryContradictionRate() { return memoryContradictionRate; }
    public void setMemoryContradictionRate(double memoryContradictionRate) {
        this.memoryContradictionRate = memoryContradictionRate;
    }
}
