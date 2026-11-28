package com.verbot.harness.dto.request;


import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

/**
 * 内部创建 Job 请求（{@code POST /api/v1/internal/harness/jobs}）。
 *
 * <p>{@code user_id/agent_id} <b>不在请求里</b>：Java 从 {@code tasks} 行解析（A9），
 * 防止 Python 伪造归属。{@code timeout_seconds} 由 Java 钳制到
 * {@code [1, verbot.harness.jobs.max-timeout-seconds]}。</p>
 *
 * <p>{@code idempotency_key} 与 {@code args_hash} 为契约里的 CHAR(64)：
 * 必须恰好 64 位十六进制（sha256），避免 CHAR 右补空格造成幂等键比较漂移。</p>
 */
public record InternalJobCreateRequest(
        @NotNull(message = "task_id 不能为空")
        Long taskId,

        @Size(max = 64, message = "run_id 长度不能超过 64")
        String runId,

        @NotBlank(message = "tool 不能为空")
        @Size(max = 64, message = "tool 长度不能超过 64")
        String tool,

        @NotBlank(message = "idempotency_key 不能为空")
        @Size(min = 64, max = 64, message = "idempotency_key 必须为 64 位十六进制")
        String idempotencyKey,

        @NotBlank(message = "args_hash 不能为空")
        @Size(min = 64, max = 64, message = "args_hash 必须为 64 位十六进制")
        String argsHash,

        @Size(max = 512, message = "args_preview 长度不能超过 512")
        String argsPreview,

        @Min(value = 0, message = "timeout_seconds 不能为负")
        Integer timeoutSeconds) {
}