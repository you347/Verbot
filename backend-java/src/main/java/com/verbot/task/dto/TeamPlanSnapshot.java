package com.verbot.task.dto;

import com.verbot.task.dto.response.TeamPlanConfirmData;

import java.util.List;

/**
 * 团队方案确认快照（WB-14，C-D11：零 schema，写父任务 {@code work_reports} 的
 * {@code conclusions} JSON 文本）。
 *
 * <p>为什么需要：{@code tasks}/{@code task_runs} 没有团队计划/依赖图列（R8），
 * 刷新/审计/幂等只能以该 JSON 快照为依据。快照包含：</p>
 * <ul>
 *   <li>{@code fingerprint}：提交计划（版本+brief+成员规范字段）的 SHA-256，用于
 *       「同一 plan 重放不重复建」与「确认后不静默换人」判定；</li>
 *   <li>{@code teamPlan}：确认时的 {@code team_plan_v1} 原文；</li>
 *   <li>{@code members}：成员 key → 子任务 {@code task_id} / {@code agent_run_id} 映射。</li>
 * </ul>
 *
 * <p>序列化使用容器内 {@code ObjectMapper}（snake_case），因此 DB 中键名为
 * {@code kind/fingerprint/parent_task_id/confirmed_at/team_plan/members}。</p>
 */
public class TeamPlanSnapshot {

    /** 固定 {@code team_plan_v1}（标记快照类型）。 */
    private String kind;

    private String fingerprint;

    private Long parentTaskId;

    /** ISO-8601 字符串（仅展示/审计，不参与判定）。 */
    private String confirmedAt;

    private TeamPlanV1 teamPlan;

    private List<TeamPlanConfirmData.MemberResult> members;

    public TeamPlanSnapshot() {
    }

    public String getKind() {
        return kind;
    }

    public void setKind(String kind) {
        this.kind = kind;
    }

    public String getFingerprint() {
        return fingerprint;
    }

    public void setFingerprint(String fingerprint) {
        this.fingerprint = fingerprint;
    }

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public String getConfirmedAt() {
        return confirmedAt;
    }

    public void setConfirmedAt(String confirmedAt) {
        this.confirmedAt = confirmedAt;
    }

    public TeamPlanV1 getTeamPlan() {
        return teamPlan;
    }

    public void setTeamPlan(TeamPlanV1 teamPlan) {
        this.teamPlan = teamPlan;
    }

    public List<TeamPlanConfirmData.MemberResult> getMembers() {
        return members;
    }

    public void setMembers(List<TeamPlanConfirmData.MemberResult> members) {
        this.members = members;
    }
}