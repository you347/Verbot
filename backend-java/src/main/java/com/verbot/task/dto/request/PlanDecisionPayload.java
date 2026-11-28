package com.verbot.task.dto.request;

import com.verbot.task.dto.TaskPlanStep;

import java.util.List;

/**
 * Java → Python 计划决策请求体（R-02），对应
 * {@code python-internal.yaml#TaskPlanDecisionRequest}。
 *
 * <p>Java 是任务状态真源：本请求只把「用户的决策 + Java 持久化的计划快照」交给 Python，
 * 让它用 {@code Command(resume=...)} 恢复挂起图；executing/cancelled 由 Java 条件更新落库。</p>
 *
 * <p>字段名由全局 Jackson snake_case 输出（decision/plan_steps/instruction/
 * expected_plan_hash/session_id）。</p>
 */
public class PlanDecisionPayload {

    /** approve / reject / edit / revise */
    private String decision;

    /** 计划步骤快照（edit 为修改后步骤；approve/reject 可带当前计划） */
    private List<TaskPlanStep> planSteps;

    /** 可选：拒绝原因/修改意见；revise 时作为重规划指令 */
    private String instruction;

    /** 用户在弹窗里看到的计划 hash（幂等键组成部分） */
    private String expectedPlanHash;

    /** 会话标识（复用 thread_id=session_id） */
    private String sessionId;

    public PlanDecisionPayload() {
    }

    public PlanDecisionPayload(String decision, List<TaskPlanStep> planSteps, String instruction,
                               String expectedPlanHash, String sessionId) {
        this.decision = decision;
        this.planSteps = planSteps;
        this.instruction = instruction;
        this.expectedPlanHash = expectedPlanHash;
        this.sessionId = sessionId;
    }

    public String getDecision() {
        return decision;
    }

    public void setDecision(String decision) {
        this.decision = decision;
    }

    public List<TaskPlanStep> getPlanSteps() {
        return planSteps;
    }

    public void setPlanSteps(List<TaskPlanStep> planSteps) {
        this.planSteps = planSteps;
    }

    public String getInstruction() {
        return instruction;
    }

    public void setInstruction(String instruction) {
        this.instruction = instruction;
    }

    public String getExpectedPlanHash() {
        return expectedPlanHash;
    }

    public void setExpectedPlanHash(String expectedPlanHash) {
        this.expectedPlanHash = expectedPlanHash;
    }

    public String getSessionId() {
        return sessionId;
    }

    public void setSessionId(String sessionId) {
        this.sessionId = sessionId;
    }
}