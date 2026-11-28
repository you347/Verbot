package com.verbot.autonomy.goal.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

import java.time.LocalDateTime;
import java.util.Map;

/**
 * 创建目标请求（{@code AutonomyGoalCreateRequest}）。
 *
 * <p>归属只取 JWT；请求体<b>不接受</b> {@code user_id}。{@code status} 固定为
 * {@code active}、{@code version} 初始 1，均由服务端写入。{@code budget_json} 为对象
 * （token/费用/时长/工具次数/并发）。</p>
 */
public class AutonomyGoalCreateRequest {

    @NotBlank(message = "不能为空")
    @Size(max = 255, message = "长度不能超过 255 个字符")
    private String title;

    private String objective;

    private String successCriteria;

    private Long agentId;

    private Integer priority;

    private String autonomyLevel;

    private Map<String, Object> budgetJson;

    private LocalDateTime nextActionAt;

    private LocalDateTime expiresAt;

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
    }

    public String getObjective() {
        return objective;
    }

    public void setObjective(String objective) {
        this.objective = objective;
    }

    public String getSuccessCriteria() {
        return successCriteria;
    }

    public void setSuccessCriteria(String successCriteria) {
        this.successCriteria = successCriteria;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Integer getPriority() {
        return priority;
    }

    public void setPriority(Integer priority) {
        this.priority = priority;
    }

    public String getAutonomyLevel() {
        return autonomyLevel;
    }

    public void setAutonomyLevel(String autonomyLevel) {
        this.autonomyLevel = autonomyLevel;
    }

    public Map<String, Object> getBudgetJson() {
        return budgetJson;
    }

    public void setBudgetJson(Map<String, Object> budgetJson) {
        this.budgetJson = budgetJson;
    }

    public LocalDateTime getNextActionAt() {
        return nextActionAt;
    }

    public void setNextActionAt(LocalDateTime nextActionAt) {
        this.nextActionAt = nextActionAt;
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
    }
}