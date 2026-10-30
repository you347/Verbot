package com.verbot.task.dto.response;

import com.verbot.task.dto.TaskPlanStep;

import java.util.List;

/**
 * 修改计划步骤响应 data，对应 {@code PUT /api/v1/tasks/{task_id}/plan-steps}。
 *
 * <p>返回落库后的计划（{@code order} 已重排为 1..N）。</p>
 */
public record TaskPlanStepsData(long taskId, List<TaskPlanStep> planSteps) {
}
