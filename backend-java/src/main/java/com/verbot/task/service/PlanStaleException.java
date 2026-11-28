package com.verbot.task.service;

/**
 * 计划已陈旧（R-02）。
 *
 * <p>用户确认/编辑计划时携带的 {@code expected_plan_hash} 与
 * {@code tasks.plan_hash} 不一致（或缺失），说明计划在弹窗打开后被重新生成/修改。</p>
 *
 * <p>契约要求：HTTP 409 + 冻结业务码 {@code PARAM_INVALID(40001)} +
 * {@code data.reason_code=plan_stale}（见 {@code java-api.yaml#taskConfirmPlan}）。
 * 映射由 {@code TaskController} 的局部 {@code @ExceptionHandler} 完成，
 * 不扩充冻结码表。</p>
 */
public class PlanStaleException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public PlanStaleException(String message) {
        super(message);
    }
}