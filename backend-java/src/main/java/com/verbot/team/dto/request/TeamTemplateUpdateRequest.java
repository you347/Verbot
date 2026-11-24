package com.verbot.team.dto.request;

import com.verbot.task.dto.TeamPlanV1;

import jakarta.validation.constraints.Size;

/**
 * 更新团队模板请求体（WB-19，{@code PUT /api/v1/team-templates/{id}}）。
 *
 * <p>name / description / plan 均可选，但至少提供一个；计划仍按 {@code team_plan_v1}
 * 形态校验（与 confirm 同口径），不校验 Agent 归属/父预算/权限（使用模板时 confirm 再做）。</p>
 */
public class TeamTemplateUpdateRequest {

    @Size(max = 100, message = "长度不能超过 100 个字符")
    private String name;

    @Size(max = 500, message = "长度不能超过 500 个字符")
    private String description;

    /** 可选的完整计划替换；为 null 表示不改计划。 */
    private TeamPlanV1 plan;

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }

    public TeamPlanV1 getPlan() {
        return plan;
    }

    public void setPlan(TeamPlanV1 plan) {
        this.plan = plan;
    }
}