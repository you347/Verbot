package com.verbot.learning.dto;

import java.time.LocalDateTime;
import java.util.List;

/**
 * 长期指标看板数据（LA-15，GET /api/v1/learning/metrics/trends?days=30）。
 */
public class LearningTrendsData {

    private int days;
    private LocalDateTime since;
    private LocalDateTime generatedAt;
    private boolean degraded;
    private String degradeReason;
    private String degradedAt;
    private List<LearningTrendPoint> points;

    public int getDays() { return days; }
    public void setDays(int days) { this.days = days; }
    public LocalDateTime getSince() { return since; }
    public void setSince(LocalDateTime since) { this.since = since; }
    public LocalDateTime getGeneratedAt() { return generatedAt; }
    public void setGeneratedAt(LocalDateTime generatedAt) { this.generatedAt = generatedAt; }
    public boolean isDegraded() { return degraded; }
    public void setDegraded(boolean degraded) { this.degraded = degraded; }
    public String getDegradeReason() { return degradeReason; }
    public void setDegradeReason(String degradeReason) { this.degradeReason = degradeReason; }
    public String getDegradedAt() { return degradedAt; }
    public void setDegradedAt(String degradedAt) { this.degradedAt = degradedAt; }
    public List<LearningTrendPoint> getPoints() { return points; }
    public void setPoints(List<LearningTrendPoint> points) { this.points = points; }
}
