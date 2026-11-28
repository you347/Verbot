package com.verbot.autonomy.goal.dto;

import java.time.LocalDateTime;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;

/**
 * 更新目标请求（{@code AutonomyGoalPatchRequest}）。
 *
 * <p>部分更新：<b>未提供</b>的字段保持不变；{@code success_criteria/budget_json/expires_at}
 * 为可空字段，显式传 {@code null} 表示清空。为此本类用 setter 记录「请求中出现过的字段」
 * （Jackson 对显式 null 也会调用 setter），服务层据此区分「缺省」与「清空」。</p>
 *
 * <p>{@code status} 承载 pause/resume/achieved/abandoned；重复相同状态幂等。
 * {@code version} 可选：提供时先做乐观锁校验（不一致 409）。</p>
 */
public class AutonomyGoalPatchRequest {

    private String title;

    private String successCriteria;

    private String status;

    private Integer priority;

    private String autonomyLevel;

    private Map<String, Object> budgetJson;

    private LocalDateTime expiresAt;

    private Integer version;

    private final Set<String> providedFields = new LinkedHashSet<>();

    /** 请求体是否显式包含某字段（含显式 null）。 */
    public boolean hasField(String field) {
        return providedFields.contains(field);
    }

    public Set<String> providedFields() {
        return Set.copyOf(providedFields);
    }

    public String getTitle() {
        return title;
    }

    public void setTitle(String title) {
        this.title = title;
        providedFields.add("title");
    }

    public String getSuccessCriteria() {
        return successCriteria;
    }

    public void setSuccessCriteria(String successCriteria) {
        this.successCriteria = successCriteria;
        providedFields.add("successCriteria");
    }

    public String getStatus() {
        return status;
    }

    public void setStatus(String status) {
        this.status = status;
        providedFields.add("status");
    }

    public Integer getPriority() {
        return priority;
    }

    public void setPriority(Integer priority) {
        this.priority = priority;
        providedFields.add("priority");
    }

    public String getAutonomyLevel() {
        return autonomyLevel;
    }

    public void setAutonomyLevel(String autonomyLevel) {
        this.autonomyLevel = autonomyLevel;
        providedFields.add("autonomyLevel");
    }

    public Map<String, Object> getBudgetJson() {
        return budgetJson;
    }

    public void setBudgetJson(Map<String, Object> budgetJson) {
        this.budgetJson = budgetJson;
        providedFields.add("budgetJson");
    }

    public LocalDateTime getExpiresAt() {
        return expiresAt;
    }

    public void setExpiresAt(LocalDateTime expiresAt) {
        this.expiresAt = expiresAt;
        providedFields.add("expiresAt");
    }

    public Integer getVersion() {
        return version;
    }

    public void setVersion(Integer version) {
        this.version = version;
        providedFields.add("version");
    }
}