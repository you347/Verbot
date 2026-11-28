package com.verbot.harness.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

/**
 * 内部取消确认（{@code POST /api/v1/internal/harness/jobs/{job_id}/cancel}）。
 *
 * <p>Python 收到用户取消后 kill 容器，再回报本接口：{@code confirmed=true → cancelled}，
 * 否则 {@code cancel_failed}（只有 kill 确认后才报成功，不假确认）。必须携带 fencing token。</p>
 */
public record InternalJobCancelRequest(
        @NotBlank(message = "worker_id 不能为空")
        @Size(max = 64, message = "worker_id 长度不能超过 64")
        String workerId,

        @NotBlank(message = "fencing_token 不能为空")
        @Size(max = 64, message = "fencing_token 长度不能超过 64")
        String fencingToken,

        @NotNull(message = "confirmed 不能为空")
        Boolean confirmed,

        @Size(max = 512, message = "error_message 长度不能超过 512")
        String errorMessage) {
}