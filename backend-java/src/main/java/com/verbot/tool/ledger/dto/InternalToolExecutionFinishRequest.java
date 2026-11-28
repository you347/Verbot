package com.verbot.tool.ledger.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 内部逻辑执行终态回写请求（{@code PUT /api/v1/internal/tool-executions/{id}/finish}）。
 *
 * <p>只接受 {@code succeeded/failed/unknown}；{@code attempt_count} 只是提示，
 * Java 以 attempts 实际行数收敛（不采信更小值）。{@code state=unknown} 时同事务发射
 * {@code tool_execution_unknown}（critical）。</p>
 */
public record InternalToolExecutionFinishRequest(
        @NotBlank(message = "state 不能为空")
        String state,

        @Min(value = 0, message = "attempt_count 不能为负")
        @Max(value = 3, message = "attempt_count 不能超过 3")
        Integer attemptCount,

        @Size(max = 255, message = "result_ref 长度不能超过 255")
        String resultRef,

        String errorClass,

        @Size(max = 64, message = "error_code 长度不能超过 64")
        String errorCode,

        @Size(max = 512, message = "error_message 长度不能超过 512")
        String errorMessage) {
}