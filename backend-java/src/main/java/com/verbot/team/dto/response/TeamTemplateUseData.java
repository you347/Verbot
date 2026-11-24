package com.verbot.team.dto.response;

import java.time.LocalDateTime;

/**
 * 模板使用计数响应（WB-19，{@code POST /api/v1/team-templates/{id}/use}）。
 *
 * <p>仅做展示统计（use_count+1 / last_used_at），不触发任何执行或确认。</p>
 */
public class TeamTemplateUseData {

    private Long id;

    private Integer useCount;

    private LocalDateTime lastUsedAt;

    public TeamTemplateUseData() {
    }

    public TeamTemplateUseData(Long id, Integer useCount, LocalDateTime lastUsedAt) {
        this.id = id;
        this.useCount = useCount;
        this.lastUsedAt = lastUsedAt;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public Integer getUseCount() {
        return useCount;
    }

    public void setUseCount(Integer useCount) {
        this.useCount = useCount;
    }

    public LocalDateTime getLastUsedAt() {
        return lastUsedAt;
    }

    public void setLastUsedAt(LocalDateTime lastUsedAt) {
        this.lastUsedAt = lastUsedAt;
    }
}