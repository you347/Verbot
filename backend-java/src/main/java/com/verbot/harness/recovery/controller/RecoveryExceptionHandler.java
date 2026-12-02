package com.verbot.harness.recovery.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.harness.recovery.execution.RecoveryExecutionException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.Map;

/**
 * 恢复触发异常 → 统一响应体（只作用于 {@code com.verbot.harness.recovery.controller}）。
 *
 * <p>机器可读原因放在 {@code data.reason_code}；HTTP 状态按失败类型映射：
 * 任务不存在 404、资格拒绝/幂等冲突 409、执行失败 502。错误文案由执行层保证已脱敏
 * （不含正文/工具参数/密钥）。</p>
 */
@RestControllerAdvice(basePackages = "com.verbot.harness.recovery.controller")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class RecoveryExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(RecoveryExceptionHandler.class);

    @ExceptionHandler(RecoveryExecutionException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handle(
            RecoveryExecutionException ex) {
        String reason = ex.getReasonCode();
        HttpStatus status;
        ResultCode code;
        switch (reason == null ? "" : reason) {
            case RecoveryExecutionException.TASK_NOT_FOUND,
                 RecoveryExecutionException.RECOVERY_NOT_FOUND -> {
                status = HttpStatus.NOT_FOUND;
                code = ResultCode.NOT_FOUND;
            }
            case RecoveryExecutionException.NOT_ELIGIBLE,
                 RecoveryExecutionException.ALREADY_EXISTS -> {
                status = HttpStatus.CONFLICT;
                code = ResultCode.ACCOUNT_EXISTS;
            }
            default -> {
                status = HttpStatus.BAD_GATEWAY;
                code = ResultCode.INTERNAL_ERROR;
            }
        }
        log.warn("恢复触发失败：status={} reason={} message={}",
                status.value(), reason, ex.getMessage());
        Map<String, String> data = reason == null ? null : Map.of("reason_code", reason);
        return ResponseEntity.status(status)
                .body(new ApiResponse<>(code.getCode(), ex.getMessage(), data));
    }
}