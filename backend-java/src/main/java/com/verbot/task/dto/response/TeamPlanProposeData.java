package com.verbot.task.dto.response;

import com.verbot.task.dto.TeamPlanV1;

/**
 * 团队方案提议响应 data（WB-14）。
 *
 * <p>{@code teamPlan} 为 Leader LLM 生成的 {@code team_plan_v1} 草案（未落库）；
 * {@code remainingBudget} 为 Java 侧计算的团队预算上限（父 {@code token_budget}
 * − 父 {@code llm_usage} − 已分配子预算；null = 父任务不限额），供前端显示/编辑预算。</p>
 */
public class TeamPlanProposeData {

    private TeamPlanV1 teamPlan;

    private Long remainingBudget;

    public TeamPlanProposeData() {
    }

    public TeamPlanProposeData(TeamPlanV1 teamPlan, Long remainingBudget) {
        this.teamPlan = teamPlan;
        this.remainingBudget = remainingBudget;
    }

    public TeamPlanV1 getTeamPlan() {
        return teamPlan;
    }

    public void setTeamPlan(TeamPlanV1 teamPlan) {
        this.teamPlan = teamPlan;
    }

    public Long getRemainingBudget() {
        return remainingBudget;
    }

    public void setRemainingBudget(Long remainingBudget) {
        this.remainingBudget = remainingBudget;
    }
}