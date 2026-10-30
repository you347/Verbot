package com.verbot.task.dto.request;

import com.verbot.task.dto.TaskPlanStep;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotEmpty;

import java.util.List;

/**
 * 修改计划步骤请求体，对应 {@code PUT /api/v1/tasks/{task_id}/plan-steps}。
 *
 * <p>数组顺序即执行顺序，服务端会把 {@code order} 重排为 1..N；整体替换
 * {@code tasks.plan_steps}，不是增量补丁。</p>
 */
public class TaskPlanStepsUpdateRequest {

    @NotEmpty(message = "计划步骤不能为空")
    @Valid
    private List<TaskPlanStep> steps;

    public List<TaskPlanStep> getSteps() {
        return steps;
    }

    public void setSteps(List<TaskPlanStep> steps) {
        this.steps = steps;
    }
}
