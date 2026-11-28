package com.verbot.autonomy.goal.controller;

import com.verbot.autonomy.goal.service.AutonomyGoalException;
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
 * Autonomy 目标异常 → 统一响应体（只作用于 {@code com.verbot.autonomy.goal} 控制器）。
 *
 * <p>与 Harness Job 的处理口径一致：409/404 复用冻结码表（40001/40401），机器可读原因
 * 放在 {@code data.reason_code}（{@code AUTONOMY_GOAL_LIMIT_EXCEEDED} /
 * {@code AUTONOMY_VERSION_CONFLICT} / {@code AUTONOMY_GOAL_STATE_CONFLICT}）。</p>
 */
@RestControllerAdvice(basePackages = "com.verbot.autonomy.goal")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class AutonomyExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(AutonomyExceptionHandler.class);

    @ExceptionHandler(AutonomyGoalException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handle(AutonomyGoalException ex) {
        log.warn("autonomy goal 请求失败：status={} reason={} message={}",
                ex.getStatus().value(), ex.getReasonCode(), ex.getMessage());
        Map<String, String> data = ex.getReasonCode() == null
                ? null : Map.of("reason_code", ex.getReasonCode());
        return ResponseEntity.status(ex.getStatus())
                .body(new ApiResponse<>(ex.getCode(), ex.getMessage(), data));
    }
}