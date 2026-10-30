package com.verbot.common.exception;

/**
 * 计划状态冲突（T32）。
 *
 * <p>用途：任务已不在「可编辑计划」的阶段（已开始执行或已结束）时，
 * 拒绝 {@code PUT /tasks/{id}/plan-steps} 与带 {@code modified_steps} 的确认。</p>
 *
 * <p>为什么单独一个异常：契约 {@code java-api.yaml} 要求该场景返回 **HTTP 409**，
 * 但冻结的 {@link com.verbot.common.api.ResultCode} 没有「任务状态冲突」业务码。
 * 因此由 {@link GlobalExceptionHandler} 映射为 409 + 冻结码 {@code PARAM_INVALID(40001)}
 * + 可读 message，**不擅自扩充码表**（缺口见 T32 报告）。</p>
 */
public class PlanStateConflictException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public PlanStateConflictException(String message) {
        super(message);
    }
}
