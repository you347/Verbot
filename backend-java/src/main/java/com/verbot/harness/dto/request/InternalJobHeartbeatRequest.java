package com.verbot.harness.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.PositiveOrZero;
import jakarta.validation.constraints.Size;

/**
 * 内部心跳请求（{@code PUT /api/v1/internal/harness/jobs/{job_id}/heartbeat}）。
 *
 * <p>happy path 只更新租约与累计字节数；{@code container_name} 首次上报后保留。
 * {@code worker_id + fencing_token} 必须与 claim 时一致，否则 409 STALE_FENCING_TOKEN。</p>
 */
public record InternalJobHeartbeatRequest(
        @NotBlank(message = "worker_id 不能为空")
        @Size(max = 64, message = "worker_id 长度不能超过 64")
        String workerId,

        @NotBlank(message = "fencing_token 不能为空")
        @Size(max = 64, message = "fencing_token 长度不能超过 64")
        String fencingToken,

        @Size(max = 128, message = "container_name 长度不能超过 128")
        String containerName,

        @PositiveOrZero(message = "stdout_bytes 不能为负")
        Long stdoutBytes,

        @PositiveOrZero(message = "stderr_bytes 不能为负")
        Long stderrBytes) {
}