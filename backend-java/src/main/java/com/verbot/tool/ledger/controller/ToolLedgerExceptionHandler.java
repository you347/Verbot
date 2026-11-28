package com.verbot.tool.ledger.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.tool.ledger.service.ToolLedgerException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.Map;

/**
 * 工具账本异常 → 统一响应体（只作用于 {@code com.verbot.tool.ledger} 控制器）。
 *
 * <p>为什么是局部 advice：404/409/503 在冻结码表里没有独立业务码，又不能扩充
 * {@code ResultCode}（common 不在本卡白名单）。这里复用 40001/40401/50001，把机器可读
 * 原因放进 {@code data.reason_code}（{@code TOOL_LEDGER_DISABLED} /
 * {@code TOOL_EXECUTION_NOT_FOUND} / {@code TOOL_EXECUTION_STATE_CONFLICT} /
 * {@code TOOL_ATTEMPT_STALE} / {@code TOOL_ATTEMPT_NOT_FOUND} / {@code TOOL_LEDGER_CONFLICT}），
 * Python 客户端据此识别且不重试 4xx。</p>
 *
 * <p>{@code basePackages} 限定确保不会改变其它模块的既有错误映射。</p>
 */
@RestControllerAdvice(basePackages = "com.verbot.tool.ledger")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class ToolLedgerExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(ToolLedgerExceptionHandler.class);

    @ExceptionHandler(ToolLedgerException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handle(ToolLedgerException ex) {
        log.warn("工具账本请求失败：status={} reason={} message={}",
                ex.getStatus().value(), ex.getReasonCode(), ex.getMessage());
        Map<String, String> data = ex.getReasonCode() == null
                ? null : Map.of("reason_code", ex.getReasonCode());
        // message 同时带 reason_code：Python 的 _extract_error_marker 按 message 关键字兜底
        String message = ex.getReasonCode() == null
                ? ex.getMessage() : ex.getReasonCode() + ": " + ex.getMessage();
        return ResponseEntity.status(ex.getStatus())
                .body(new ApiResponse<>(ex.getCode(), message, data));
    }
}