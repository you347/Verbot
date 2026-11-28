package com.verbot.harness.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;

/**
 * 内部结果上报（{@code PUT /api/v1/internal/harness/jobs/{job_id}/result}）。
 *
 * <p>{@code state} 只允许结果目标态：{@code succeeded/failed/timed_out/cancelled/cancel_failed/unknown}。
 * {@code spool_ref} 若提供，必须等于标准相对引用 {@code {user_id}/{task_id}/{job_id}}
 * （Java 不把它当任意路径使用，仅做等值校验与落库审计）。</p>
 */
public record InternalJobResultRequest(
        @NotBlank(message = "worker_id 不能为空")
        @Size(max = 64, message = "worker_id 长度不能超过 64")
        String workerId,

        @NotBlank(message = "fencing_token 不能为空")
        @Size(max = 64, message = "fencing_token 长度不能超过 64")
        String fencingToken,

        @NotBlank(message = "state 不能为空")
        @Size(max = 24, message = "state 长度不能超过 24")
        String state,

        Integer exitCode,

        Boolean timedOut,

        Boolean cancelled,

        Boolean truncated,

        @PositiveOrZero(message = "stdout_bytes 不能为负")
        Long stdoutBytes,

        @PositiveOrZero(message = "stderr_bytes 不能为负")
        Long stderrBytes,

        @Size(max = 64, message = "error_code 长度不能超过 64")
        String errorCode,

        @Size(max = 512, message = "error_message 长度不能超过 512")
        String errorMessage,

        @Size(max = 255, message = "spool_ref 长度不能超过 255")
        String spoolRef) {
}