package com.verbot.task.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 计划步骤（plan 模式）。
 *
 * <p>由 Python 规划器生成、用户在计划确认弹窗里确认后落库到 {@code tasks.plan_steps}。
 * 与 {@code task_steps}（实际执行日志）是两回事：这里是**打算怎么做**，
 * 那里是**实际做了什么**。两者不强行 1:1 对齐 —— 编排器是 ReAct 循环，
 * 真实步数可能与计划步数不同，硬映射只会造出假的对应关系。</p>
 *
 * @param order       步骤序号（从 1 开始）
 * @param description 步骤描述
 * @param tool        预期使用的工具代码；不需要工具时为 {@code none}
 */
public record TaskPlanStep(
        Integer order,
        @NotBlank @Size(max = 500) String description,
        String tool) {
}
