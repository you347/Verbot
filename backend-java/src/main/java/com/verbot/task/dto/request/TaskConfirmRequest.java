package com.verbot.task.dto.request;

import com.verbot.task.dto.TaskPlanStep;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 确认/决策计划请求体，对应 {@code java-api.yaml#TaskConfirmRequest}（文档 7.3）。
 *
 * <p>R-02 additive：新增 {@code decision/expected_plan_hash/instruction}；
 * {@code confirmed/modified_steps} 保留兼容。{@code decision} 缺省时按
 * {@code confirmed} 走旧路径（文本确认 / stop），{@code decision} 非空时以其为准。</p>
 */
public class TaskConfirmRequest {

    @NotNull(message = "不能为空")
    private Boolean confirmed;

    /**
     * 计划决策（R-02）：approve / reject / edit。
     *
     * <p>null=旧客户端，走旧路径；edit 必须带 {@code modifiedSteps}；
     * approve 可带 {@code modifiedSteps}（等价先改后批）；reject 不允许改计划。</p>
     */
    private String decision;

    /**
     * 用户在弹窗里看到的计划 SHA-256（小写 hex）。
     *
     * <p>{@code tasks.plan_hash} 非空时必须提供且一致，否则 409 plan_stale；
     * 旧任务无 plan_hash 时忽略。</p>
     */
    private String expectedPlanHash;

    /** 可选：拒绝原因 / 修改意见（≤500 字）。 */
    @Size(max = 500, message = "不能超过 500 字")
    private String instruction;

    /**
     * 用户在确认弹窗里修改后的计划步骤（T32）。
     *
     * <p>非空时先按与 {@code PUT /tasks/{id}/plan-steps} 相同的校验与状态约束
     * 覆盖 {@code tasks.plan_steps}（并更新 plan_hash/plan_version），再执行确认；
     * 为空时行为与改动前完全一致。</p>
     */
    @Valid
    private List<TaskPlanStep> modifiedSteps;

    public Boolean getConfirmed() {
        return confirmed;
    }

    public void setConfirmed(Boolean confirmed) {
        this.confirmed = confirmed;
    }

    public String getDecision() {
        return decision;
    }

    public void setDecision(String decision) {
        this.decision = decision;
    }

    public String getExpectedPlanHash() {
        return expectedPlanHash;
    }

    public void setExpectedPlanHash(String expectedPlanHash) {
        this.expectedPlanHash = expectedPlanHash;
    }

    public String getInstruction() {
        return instruction;
    }

    public void setInstruction(String instruction) {
        this.instruction = instruction;
    }

    public List<TaskPlanStep> getModifiedSteps() {
        return modifiedSteps;
    }

    public void setModifiedSteps(List<TaskPlanStep> modifiedSteps) {
        this.modifiedSteps = modifiedSteps;
    }
}