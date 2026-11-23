package com.verbot.task.dto.request;

import com.verbot.task.dto.TeamPlanV1;

import jakarta.validation.constraints.NotNull;

/**
 * 团队方案确认请求（WB-14，{@code POST /api/v1/tasks/{task_id}/team-plan/confirm}）。
 *
 * <p>携带用户预览/编辑后的 {@code team_plan_v1}；Java confirm 是校验权威：
 * 归属/成员数/环/限额/预算/权限交集/worktree 前置全部通过后，才在**一次事务**内
 * 创建 2~4 个子任务 + 子 run + 收窄 mandate（复用 Stage B 路径）。</p>
 */
public class TeamPlanConfirmRequest {

    @NotNull(message = "team_plan 不能为空")
    private TeamPlanV1 teamPlan;

    public TeamPlanV1 getTeamPlan() {
        return teamPlan;
    }

    public void setTeamPlan(TeamPlanV1 teamPlan) {
        this.teamPlan = teamPlan;
    }
}