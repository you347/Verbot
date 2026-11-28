package com.verbot.tool.ledger.dto;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 内部 attempt 终态回写请求（{@code PUT /api/v1/internal/tool-executions/{id}/attempts/{no}}）。
 *
 * <p>只接受 {@code succeeded/failed/unknown}（非终态值 → 400）；{@code duration_ms} 只是提示，
 * Java 以 {@code started_at/finished_at} 差值落库（缺时间时取本值，钳制非负）。</p>
 */
public record InternalToolAttemptFinishRequest(
        @NotBlank(message = "state 不能为空")
        String state,

        @Min(value = 0, message = "duration_ms 不能为负")
        Integer durationMs,

        String errorClass,

        @Size(max = 255, message = "result_ref 长度不能超过 255")
        String resultRef) {
}