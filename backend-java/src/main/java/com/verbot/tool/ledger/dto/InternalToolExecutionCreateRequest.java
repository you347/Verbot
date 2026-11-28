package com.verbot.tool.ledger.dto;

import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/**
 * 内部创建逻辑执行请求（{@code POST /api/v1/internal/tool-executions}，C3-C 契约）。
 *
 * <p>{@code user_id/agent_id} <b>不在请求里</b>：Java 从 {@code tasks} 行解析归属，
 * 不信任客户端自报。完整参数不落 Java：只收 {@code args_hash} 与脱敏 {@code args_preview}。</p>
 *
 * <p>{@code idempotency_key}/{@code args_hash} 是 CHAR(64) sha256，必须恰好 64 位小写十六进制，
 * 避免 CHAR 右补空格造成幂等键比较漂移。</p>
 */
public record InternalToolExecutionCreateRequest(
        @NotNull(message = "task_id 不能为空")
        Long taskId,

        @Size(max = 64, message = "run_id 长度不能超过 64")
        String runId,

        @NotNull(message = "step_order 不能为空")
        @Min(value = 0, message = "step_order 不能为负")
        Integer stepOrder,

        @NotBlank(message = "tool_call_id 不能为空")
        @Size(max = 64, message = "tool_call_id 长度不能超过 64")
        String toolCallId,

        @NotBlank(message = "tool 不能为空")
        @Size(max = 64, message = "tool 长度不能超过 64")
        String tool,

        @NotBlank(message = "idempotency_key 不能为空")
        @Pattern(regexp = "^[0-9a-f]{64}$", message = "idempotency_key 必须为 64 位小写十六进制")
        String idempotencyKey,

        @NotBlank(message = "args_hash 不能为空")
        @Pattern(regexp = "^[0-9a-f]{64}$", message = "args_hash 必须为 64 位小写十六进制")
        String argsHash,

        @Size(max = 512, message = "args_preview 长度不能超过 512")
        String argsPreview,

        String retryMode,

        Integer maxAttempts) {
}