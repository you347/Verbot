package com.verbot.callback.dto;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

import java.util.List;

/**
 * 计划执行对账回调请求体（R-02J2）。
 *
 * <p>用途：{@code POST /api/v1/callback/tasks/{task_id}/plan-progress}，Python 执行期
 * 批量上报「计划 vs 实际」状态，由 Java 按 {@code (task_id, run_id, step_order)} 幂等
 * upsert 表 {@code task_plan_steps}。</p>
 *
 * <p><b>边界</b>：只写对账表，不改 {@code tasks} / {@code task_steps} / 任务状态机。
 * {@code description}/{@code tool} 缺省时由服务端回退 {@code tasks.plan_steps} 同 order
 * 的现有值（仍无则为空串），不伪造。</p>
 *
 * <p>命名说明：Java 字段 camelCase，由 {@code spring.jackson.property-naming-strategy:
 * SNAKE_CASE} 保证对外为 {@code run_id} / {@code evidence_step_order}。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackTaskPlanProgressRequest}。</p>
 */
public class CallbackTaskPlanProgressRequest {

    /**
     * 来源运行 ID（{@code task_runs.run_id}，最长 36）。
     *
     * <p>可为空：旧版 Python 尚未接 run 维度时为 legacy 上报，按
     * {@code run_id IS NULL} 幂等（MySQL 唯一键对 NULL 不判重，服务端先更新后插入）。
     */
    @Size(max = 36, message = "run_id 最长 36 字符")
    private String runId;

    /** 对账步骤（空数组为无操作：upserted=0）。 */
    @NotNull(message = "不能为空")
    @Size(max = 200, message = "steps 最多 200 条")
    @Valid
    private List<Step> steps;

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public List<Step> getSteps() {
        return steps;
    }

    public void setSteps(List<Step> steps) {
        this.steps = steps;
    }

    /**
     * 单条对账步骤。
     *
     * <p>{@code status} 白名单：{@code pending/done/skipped/failed/extra}；
     * {@code extra} 表示计划外的实际步骤（尽力匹配，不伪造 done）。</p>
     */
    public static class Step {

        /** 计划步骤序号（从 1 开始，1..N）；同一请求内不得重复。 */
        @NotNull(message = "不能为空")
        @Min(value = 1, message = "必须不小于 1")
        private Integer order;

        /** 步骤描述；缺省/空时回退 {@code tasks.plan_steps} 同 order 的值，仍无则为空串。 */
        @Size(max = 500, message = "最长 500 字符")
        private String description;

        /** 工具代码；缺省/空时回退 {@code tasks.plan_steps} 同 order 的值，仍无则为空串。 */
        @Size(max = 50, message = "最长 50 字符")
        private String tool;

        /** 对账状态：pending/done/skipped/failed/extra。 */
        @NotBlank(message = "不能为空")
        private String status;

        /** 对应的 {@code task_steps.step_order}（尽力匹配；未匹配为 null）。 */
        @Min(value = 1, message = "必须不小于 1")
        private Integer evidenceStepOrder;

        public Integer getOrder() {
            return order;
        }

        public void setOrder(Integer order) {
            this.order = order;
        }

        public String getDescription() {
            return description;
        }

        public void setDescription(String description) {
            this.description = description;
        }

        public String getTool() {
            return tool;
        }

        public void setTool(String tool) {
            this.tool = tool;
        }

        public String getStatus() {
            return status;
        }

        public void setStatus(String status) {
            this.status = status;
        }

        public Integer getEvidenceStepOrder() {
            return evidenceStepOrder;
        }

        public void setEvidenceStepOrder(Integer evidenceStepOrder) {
            this.evidenceStepOrder = evidenceStepOrder;
        }
    }
}