package com.verbot.callback.dto;

import jakarta.validation.constraints.NotNull;

import com.verbot.task.dto.TaskPlanStep;

import java.util.List;

/**
 * 回调任务计划请求体。
 *
 * <p>用途：{@code PUT /api/v1/callback/tasks/{task_id}/plan}，Python 生成计划后回调，
 * 由 Java 写入 {@code tasks.plan_steps}。</p>
 *
 * <p>为什么单独一个回调而不是塞进 status：计划与状态变更的生命周期不同 ——
 * 计划只写一次（生成时），状态会被反复更新。混在一起会让幂等与并发都变复杂。</p>
 */
public class CallbackTaskPlanRequest {

    /** 幂等键（可选）：重复投递同一 request_id 只落库一次。 */
    private String requestId;

    /** 计划步骤；空列表表示"生成失败/无计划"。 */
    @NotNull(message = "不能为空")
    private List<TaskPlanStep> steps;

    /**
     * Python 侧计算的可选计划 hash（R-02：小写 hex），仅用于日志交叉核对。
     *
     * <p>落库值由 Java 按自身规范化序列化重算（{@code PlanHashSupport}），
     * 保证与 confirm/edit 的 hash 同源；不一致只 WARN，不采用 Python 值。</p>
     */
    private String planHash;

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public List<TaskPlanStep> getSteps() {
        return steps;
    }

    public void setSteps(List<TaskPlanStep> steps) {
        this.steps = steps;
    }

    public String getPlanHash() {
        return planHash;
    }

    public void setPlanHash(String planHash) {
        this.planHash = planHash;
    }
}
