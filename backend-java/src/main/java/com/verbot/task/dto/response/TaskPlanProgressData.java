package com.verbot.task.dto.response;

import java.util.List;

/**
 * 计划 vs 实际对账（R-02），对应 {@code java-api.yaml#TaskPlanProgress}。
 *
 * <p>数据源 {@code task_plan_steps}（Python 执行期 best-effort 写入，Java 只读）。
 * 进度按**实际状态**计算：{@code percent = round((done+skipped+failed) / total * 100)}，
 * {@code extra} 不计入 total、也不虚增进度（V-7）。</p>
 *
 * @param runId   对账所属 run（无 run 的异常写入为 null）
 * @param total   计划步骤总数（不含 extra 行）
 * @param done    已完成计划步骤数
 * @param skipped 被跳过的计划步骤数
 * @param failed  失败的计划步骤数
 * @param pending 尚未执行的计划步骤数
 * @param extra   计划外实际步骤数
 * @param percent 按实际状态计算的进度百分比（0-100）
 * @param steps   对账行（计划步骤 + extra），按 step_order 升序
 */
public record TaskPlanProgressData(String runId,
                                   int total,
                                   int done,
                                   int skipped,
                                   int failed,
                                   int pending,
                                   int extra,
                                   int percent,
                                   List<Step> steps) {

    /** 单条对账行。 */
    public record Step(Integer order,
                       String description,
                       String tool,
                       String status,
                       Integer evidenceStepOrder) {
    }
}