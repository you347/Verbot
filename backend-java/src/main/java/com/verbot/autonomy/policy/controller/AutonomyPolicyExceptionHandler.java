package com.verbot.autonomy.policy.controller;

import com.verbot.autonomy.policy.service.AutonomyPolicyException;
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
 * Autonomy 策略异常 → 统一响应体（只作用于 {@code com.verbot.autonomy.policy} 控制器）。
 *
 * <p>400/409 复用冻结码表（40001），机器可读原因放在 {@code data.reason_code}
 * （{@code AUTONOMY_VERSION_CONFLICT}）。</p>
 */
@RestControllerAdvice(basePackages = "com.verbot.autonomy.policy")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class AutonomyPolicyExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(AutonomyPolicyExceptionHandler.class);

    @ExceptionHandler(AutonomyPolicyException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handle(AutonomyPolicyException ex) {
        log.warn("autonomy policy 请求失败：status={} reason={} message={}",
                ex.getStatus().value(), ex.getReasonCode(), ex.getMessage());
        Map<String, String> data = ex.getReasonCode() == null
                ? null : Map.of("reason_code", ex.getReasonCode());
        return ResponseEntity.status(ex.getStatus())
                .body(new ApiResponse<>(ex.getCode(), ex.getMessage(), data));
    }
}