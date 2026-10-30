package com.verbot.task.dto.request;

import com.verbot.task.dto.TaskPlanStep;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;

import java.util.List;

/**
 * 确认计划请求体，对应 {@code java-api.yaml#TaskConfirmRequest}（文档 7.3）。
 */
public class TaskConfirmRequest {

    @NotNull(message = "不能为空")
    private Boolean confirmed;

    /**
     * 用户在确认弹窗里修改后的计划步骤（T32）。
     *
     * <p>非空时先按与 {@code PUT /tasks/{id}/plan-steps} 相同的校验与状态约束
     * 覆盖 {@code tasks.plan_steps}，再执行确认；为空时行为与改动前完全一致。</p>
     */
    @Valid
    private List<TaskPlanStep> modifiedSteps;

    public Boolean getConfirmed() {
        return confirmed;
    }

    public void setConfirmed(Boolean confirmed) {
        this.confirmed = confirmed;
    }

    public List<TaskPlanStep> getModifiedSteps() {
        return modifiedSteps;
    }

    public void setModifiedSteps(List<TaskPlanStep> modifiedSteps) {
        this.modifiedSteps = modifiedSteps;
    }
}