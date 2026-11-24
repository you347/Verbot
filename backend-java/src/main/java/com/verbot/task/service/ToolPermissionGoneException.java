package com.verbot.task.service;

/**
 * 审批请求已过期/已结束（V2-A1）：HTTP 410 Gone，固定口径（不回退为可重试）。
 *
 * <p>由 {@code TaskController} 的 {@code @ExceptionHandler} 映射为 410 + body 40001；
 * 前端据此把请求标记为 {@code expired}，不再重试。</p>
 */
public class ToolPermissionGoneException extends RuntimeException {

    private static final long serialVersionUID = 1L;

    public ToolPermissionGoneException(String message) {
        super(message);
    }
}