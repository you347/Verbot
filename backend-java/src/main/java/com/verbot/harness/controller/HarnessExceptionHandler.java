package com.verbot.harness.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.harness.service.HarnessJobException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

import java.util.Map;

/**
 * Harness Job 异常 → 统一响应体（只作用于 {@code com.verbot.harness} 控制器）。
 *
 * <p>为什么是局部 advice：409/410/429/503 四种语义在冻结码表里没有对应业务码，
 * 又不能扩充 {@code ResultCode}（common 不在本卡白名单）。这里复用 40001/40401/42901/50001，
 * 把机器可读原因放进 {@code data.reason_code}（{@code STALE_FENCING_TOKEN} /
 * {@code JOB_UNKNOWN} / {@code OUTPUT_EXPIRED} / {@code USER_QUEUED} 等）。</p>
 *
 * <p>{@code basePackages} 限定确保不会改变其它模块（task/output/callback 等）的既有错误映射。</p>
 */
@RestControllerAdvice(basePackages = "com.verbot.harness")
@Order(Ordered.HIGHEST_PRECEDENCE)
public class HarnessExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(HarnessExceptionHandler.class);

    @ExceptionHandler(HarnessJobException.class)
    public ResponseEntity<ApiResponse<Map<String, String>>> handle(HarnessJobException ex) {
        log.warn("harness job 请求失败：status={} reason={} message={}",
                ex.getStatus().value(), ex.getReasonCode(), ex.getMessage());
        Map<String, String> data = ex.getReasonCode() == null
                ? null : Map.of("reason_code", ex.getReasonCode());
        return ResponseEntity.status(ex.getStatus())
                .body(new ApiResponse<>(ex.getCode(), ex.getMessage(), data));
    }
}