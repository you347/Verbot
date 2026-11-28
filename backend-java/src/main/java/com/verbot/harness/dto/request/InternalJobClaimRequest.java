package com.verbot.harness.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

/**
 * 内部 claim 请求（{@code POST /api/v1/internal/harness/jobs/{job_id}/claim}）。
 *
 * @param workerId 执行者 ID（Python Job Manager 实例标识）；同一 worker 重复 claim 幂等
 */
public record InternalJobClaimRequest(
        @NotBlank(message = "worker_id 不能为空")
        @Size(max = 64, message = "worker_id 长度不能超过 64")
        String workerId) {
}