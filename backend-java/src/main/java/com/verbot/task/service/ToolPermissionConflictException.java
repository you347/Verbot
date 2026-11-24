package com.verbot.task.service;

/**
 * 审批状态冲突（V2-A1）：同一 request_id 已用不同决定返回，或本地记录状态不允许本次回执。
 *
 * <p>契约要求 HTTP 409；冻结码表无「审批冲突」，由 {@code TaskController} 的
 * {@code @ExceptionHandler} 映射为 409 + body 40001（与 T32 同口径，不扩充码表）。</p>
 */
public class ToolPermissionConflictException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public ToolPermissionConflictException(String message) {
        super(message);
    }
}