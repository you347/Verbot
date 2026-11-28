package com.verbot.tool.ledger.dto;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

/**
 * 内部开始 attempt 请求（{@code POST /api/v1/internal/tool-executions/{id}/attempts}）。
 *
 * <p>{@code attempt_no} 从 1 起；{@code error_class/delay_ms} 可选，供
 * {@code tool_retry_scheduled} 事件使用（缺省由 Java 按上一 attempt 与时间差补齐）。</p>
 */
public record InternalToolAttemptStartRequest(
        @NotNull(message = "attempt_no 不能为空")
        @Min(value = 1, message = "attempt_no 必须 >= 1")
        @Max(value = 3, message = "attempt_no 不能超过 3")
        Integer attemptNo,

        @Size(max = 64, message = "worker_id 长度不能超过 64")
        String workerId,

        @Size(max = 64, message = "fencing_token 长度不能超过 64")
        String fencingToken,

        String errorClass,

        @Min(value = 0, message = "delay_ms 不能为负")
        @Max(value = 30000, message = "delay_ms 不能超过 30000")
        Integer delayMs) {
}