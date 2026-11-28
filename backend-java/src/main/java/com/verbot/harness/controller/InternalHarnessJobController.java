package com.verbot.harness.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.harness.dto.JobCancelData;
import com.verbot.harness.dto.internal.InternalJobClaimData;
import com.verbot.harness.dto.internal.InternalJobCreateData;
import com.verbot.harness.dto.internal.InternalJobHeartbeatData;
import com.verbot.harness.dto.internal.InternalJobListData;
import com.verbot.harness.dto.internal.InternalJobResultData;
import com.verbot.harness.dto.request.InternalJobCancelRequest;
import com.verbot.harness.dto.request.InternalJobClaimRequest;
import com.verbot.harness.dto.request.InternalJobCreateRequest;
import com.verbot.harness.dto.request.InternalJobHeartbeatRequest;
import com.verbot.harness.dto.request.InternalJobResultRequest;
import com.verbot.harness.service.HarnessJobService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 内部 Job 控制通道（Python → Java，H3A-J · R-Batch3A-规划 §3.2）。
 *
 * <p>挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}（SaTokenConfig 已放行该前缀），<b>不修改任何安全配置</b>。</p>
 *
 * <p>所有写操作带 fencing：claim 返回 token，heartbeat/result/cancel 必须回传同一 token；
 * 旧 worker 迟到写入 → 409 {@code STALE_FENCING_TOKEN}。错误语义（404/409/429/503/410）
 * 由 {@link HarnessExceptionHandler} 统一转换。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/harness/jobs")
public class InternalHarnessJobController {

    private final HarnessJobService jobService;

    public InternalHarnessJobController(HarnessJobService jobService) {
        this.jobService = jobService;
    }

    /** 创建（幂等：同一 idempotency_key 返回已有 Job，不重复写事件）。 */
    @PostMapping
    public ApiResponse<InternalJobCreateData> create(
            @Valid @RequestBody InternalJobCreateRequest request) {
        return ApiResponse.ok(jobService.create(request));
    }

    /** 列表（Python 轮询 queued；按 created_at ASC）。 */
    @GetMapping
    public ApiResponse<InternalJobListData> list(
            @RequestParam(value = "state", required = false) String state,
            @RequestParam(value = "limit", required = false) Integer limit) {
        return ApiResponse.ok(jobService.listInternal(state, limit));
    }

    /** claim：事务 + 行锁；同一 worker 幂等，单赢家；配额超限 429。 */
    @PostMapping("/{job_id}/claim")
    public ApiResponse<InternalJobClaimData> claim(
            @PathVariable("job_id") String jobId,
            @Valid @RequestBody InternalJobClaimRequest request) {
        return ApiResponse.ok(jobService.claim(jobId, request));
    }

    /** 心跳：续约 + 容器名/字节数；返回当前 state。 */
    @PutMapping("/{job_id}/heartbeat")
    public ApiResponse<InternalJobHeartbeatData> heartbeat(
            @PathVariable("job_id") String jobId,
            @Valid @RequestBody InternalJobHeartbeatRequest request) {
        return ApiResponse.ok(jobService.heartbeat(jobId, request));
    }

    /** 结果：token 校验；终态幂等；终态不可逆。 */
    @PutMapping("/{job_id}/result")
    public ApiResponse<InternalJobResultData> result(
            @PathVariable("job_id") String jobId,
            @Valid @RequestBody InternalJobResultRequest request) {
        return ApiResponse.ok(jobService.result(jobId, request));
    }

    /** 内部取消确认：confirmed=true → cancelled，否则 cancel_failed（必须 token）。 */
    @PostMapping("/{job_id}/cancel")
    public ApiResponse<JobCancelData> cancel(
            @PathVariable("job_id") String jobId,
            @Valid @RequestBody InternalJobCancelRequest request) {
        return ApiResponse.ok(jobService.internalCancel(jobId, request));
    }
}