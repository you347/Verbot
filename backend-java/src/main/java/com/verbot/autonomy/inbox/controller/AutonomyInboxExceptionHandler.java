package com.verbot.autonomy.inbox.controller;

import com.verbot.autonomy.inbox.service.AutonomyInboxException;
import com.verbot.common.api.ApiResponse;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.Map;

/**
 * Autonomy 收件箱异常 → 统一响应体（只作用于 {@code com.verbot.autonomy.inbox} 控制器）。
 *
 * <p>409/404/503 复用冻结码表（40001/40401/50001），机器可读原因放在
 * {@code data.reason_code}（{@code AUTONOMY_INBOX_LEASE_HELD} 等）。</p>
 */
@RestControllerAdvice(basePackages = "com.verbot.autonomy.inbox")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class AutonomyInboxExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(AutonomyInboxExceptionHandler.class);

    @ExceptionHandler(AutonomyInboxException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handle(AutonomyInboxException ex) {
        log.warn("autonomy inbox 请求失败：status={} reason={} message={}",
                ex.getStatus().value(), ex.getReasonCode(), ex.getMessage());
        Map<String, String> data = ex.getReasonCode() == null
                ? null : Map.of("reason_code", ex.getReasonCode());
        return ResponseEntity.status(ex.getStatus())
                .body(new ApiResponse<>(ex.getCode(), ex.getMessage(), data));
    }
}