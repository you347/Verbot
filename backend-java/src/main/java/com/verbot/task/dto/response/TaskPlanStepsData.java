package com.verbot.task.dto.response;

import com.verbot.task.dto.TaskPlanStep;

import java.util.List;

/**
 * 修改计划步骤响应 data，对应 {@code PUT /api/v1/tasks/{task_id}/plan-steps}。
 *
 * <p>返回落库后的计划（{@code order} 已重排为 1..N），以及 R-02 新增的
 * {@code plan_hash/plan_version}——前端保存后必须用它们刷新待确认计划，
 * 否则随后的确认会因 hash 变化被判为 plan_stale。</p>
 */
public record TaskPlanStepsData(long taskId,
                                List<TaskPlanStep> planSteps,
                                String planHash,
                                Integer planVersion) {

    /** 兼容旧调用方（仅计划步骤）。 */
    public TaskPlanStepsData(long taskId, List<TaskPlanStep> planSteps) {
        this(taskId, planSteps, null, null);
    }
}