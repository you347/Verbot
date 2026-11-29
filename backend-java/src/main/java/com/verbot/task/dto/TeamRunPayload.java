package com.verbot.task.dto;

import java.util.ArrayList;
import java.util.List;

/**
 * 团队执行请求体（WB-15，Java → Python 内部 {@code POST /api/v1/internal/tasks/{id}/team-run}）。
 *
 * <p>父任务 + 计划快照已确认；成员是 WB-14 创建的既有子任务/run。Python 只调度并触发
 * 既有 run（经 Java 内部端点 {@code /runs/{run_id}/execute}），不新建实体。</p>
 */
public class TeamRunPayload {

    private Long parentTaskId;

    /** 父任务 Agent（父汇总 work_report 归属）。 */
    private Long parentAgentId;

    private Long userId;

    private String sessionId;

    private String workspacePath;

    /**
     * 父任务 run_id（R-10J）：Java 在启动团队执行时创建/复用一条<b>不占并发槽</b>的父 run，
     * 供 Python 每 30s 上报心跳（失联按心跳判）；父任务终态回调原样带回以收口该 run。
     * 旧调用未携带时为 {@code null}（Python 跳过父心跳，行为与改前一致）。
     */
    private String runId;

    /** 已确认的 {@code team_plan_v1}（留痕；Python 只读不落库）。 */
    private TeamPlanV1 plan;

    private List<TeamRunMemberPayload> members = new ArrayList<>();

    public Long getParentTaskId() {
        return parentTaskId;
    }

    public void setParentTaskId(Long parentTaskId) {
        this.parentTaskId = parentTaskId;
    }

    public Long getParentAgentId() {
        return parentAgentId;
    }

    public void setParentAgentId(Long parentAgentId) {
        this.parentAgentId = parentAgentId;
    }

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }

    public String getWorkspacePath() {
        return workspacePath;
    }

    public void setWorkspacePath(String workspacePath) {
        this.workspacePath = workspacePath;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public TeamPlanV1 getPlan() {
        return plan;
    }

    public void setPlan(TeamPlanV1 plan) {
        this.plan = plan;
    }

    public List<TeamRunMemberPayload> getMembers() {
        return members;
    }

    public void setMembers(List<TeamRunMemberPayload> members) {
        this.members = members;
    }
}