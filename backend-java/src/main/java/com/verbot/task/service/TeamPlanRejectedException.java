package com.verbot.task.service;

/**
 * 团队方案确认被拒（WB-14 Stage C1）。
 *
 * <p>用途：把「归属/成员数/环/限额/预算/权限交集/worktree 前置」等可预期拒绝从
 * service/tx 带到端点层，统一映射为 HTTP 400（{@code team_plan_exists} 为 409）
 * + 冻结码 40001，message 形如 {@code reason_code：可读说明}（不新增错误码语义）。</p>
 *
 * <p>reason_code 稳定枚举（供单测/前端判断）：</p>
 * <ul>
 *   <li>{@code team_disabled}：Java 开关关闭（{@code verbot.team.enabled=false}）；</li>
 *   <li>{@code parent_not_top_level}：子任务不可再组建团队；</li>
 *   <li>{@code invalid_request}：JSON 形态/枚举/长度非法；</li>
 *   <li>{@code members_limit}：成员数不在 2..4；</li>
 *   <li>{@code dependency_unknown}/{@code dependency_cycle}/{@code dependency_self}；</li>
 *   <li>{@code agent_duplicate_parallel}：同 Agent 多成员无串行依赖；</li>
 *   <li>{@code agent_not_allowed}：Agent 不属于当前用户/已删除；</li>
 *   <li>{@code parent_not_authorized}：父 mandate 缺失/撤销；</li>
 *   <li>{@code permission_widening}/{@code no_effective_tools}：权限只收紧；</li>
 *   <li>{@code budget_exhausted}：成员预算非正或 Σ 超父剩余；</li>
 *   <li>{@code children_limit}：父任务子任务已达 4；</li>
 *   <li>{@code timeout_exhausted}：父任务 1800s 总超时耗尽；</li>
 *   <li>{@code agent_busy}：同 Agent 在父任务下已有运行中子任务；</li>
 *   <li>{@code worktree_not_git}：worktree 隔离要求父工作区为 git 仓库根；</li>
 *   <li>{@code team_plan_exists}：父任务已有确认过的团队方案（不静默换人）。</li>
 * </ul>
 */
public class TeamPlanRejectedException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    private final String reasonCode;

    private final int httpStatus;

    public TeamPlanRejectedException(String reasonCode, String message) {
        this(reasonCode, message, 400);
    }

    public TeamPlanRejectedException(String reasonCode, String message, int httpStatus) {
        super(message);
        this.reasonCode = reasonCode;
        this.httpStatus = httpStatus;
    }

    /** 父任务已有确认快照且提交计划不同：409（不静默换人）。 */
    public static TeamPlanRejectedException conflict(String message) {
        return new TeamPlanRejectedException("team_plan_exists", message, 409);
    }

    public String getReasonCode() {
        return reasonCode;
    }

    public int getHttpStatus() {
        return httpStatus;
    }
}