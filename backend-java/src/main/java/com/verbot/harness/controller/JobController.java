package com.verbot.harness.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.harness.dto.JobCancelData;
import com.verbot.harness.dto.JobListData;
import com.verbot.harness.dto.JobOutputData;
import com.verbot.harness.dto.JobPublic;
import com.verbot.harness.dto.JobRetryData;
import com.verbot.harness.service.HarnessJobOutputService;
import com.verbot.harness.service.HarnessJobService;

import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 公共 Job 接口（用户 JWT 通道，H3A-J · R-Batch3A-规划 §3.2）。
 *
 * <p>端点：</p>
 * <ul>
 *   <li>GET  /api/v1/jobs                     列表（keyset：created_at DESC, job_id DESC）</li>
 *   <li>GET  /api/v1/jobs/{job_id}            详情</li>
 *   <li>GET  /api/v1/jobs/{job_id}/output     输出游标（stdout/stderr）</li>
 *   <li>POST /api/v1/jobs/{job_id}/cancel     取消（queued 直接确认；running 只请求）</li>
 *   <li>POST /api/v1/jobs/{job_id}/retry      人工重试 failed/timed_out（创建新 Job）</li>
 * </ul>
 *
 * <p>不存在/越权/任务软删统一 404。公共 DTO 不含
 * {@code worker_id/fencing_token/container_name/spool_ref/lease_expires_at}。</p>
 */
@RestController
@RequestMapping("/api/v1/jobs")
public class JobController {

    private final HarnessJobService jobService;

    private final HarnessJobOutputService outputService;

    public JobController(HarnessJobService jobService, HarnessJobOutputService outputService) {
        this.jobService = jobService;
        this.outputService = outputService;
    }

    @GetMapping
    public ApiResponse<JobListData> list(
            @RequestParam(value = "task_id", required = false) Long taskId,
            @RequestParam(value = "state", required = false) String state,
            @RequestParam(value = "limit", required = false) Integer limit,
            @RequestParam(value = "cursor", required = false) String cursor) {
        return ApiResponse.ok(jobService.list(currentUserId(), taskId, state, limit, cursor));
    }

    @GetMapping("/{job_id}")
    public ApiResponse<JobPublic> detail(@PathVariable("job_id") String jobId) {
        return ApiResponse.ok(jobService.detail(currentUserId(), jobId));
    }

    @GetMapping("/{job_id}/output")
    public ApiResponse<JobOutputData> output(
            @PathVariable("job_id") String jobId,
            @RequestParam(value = "stream", required = false) String stream,
            @RequestParam(value = "cursor", required = false) Long cursor,
            @RequestParam(value = "max_bytes", required = false) Integer maxBytes) {
        return ApiResponse.ok(outputService.read(currentUserId(), jobId, stream, cursor, maxBytes));
    }

    @PostMapping("/{job_id}/cancel")
    public ApiResponse<JobCancelData> cancel(@PathVariable("job_id") String jobId) {
        return ApiResponse.ok(jobService.userCancel(currentUserId(), jobId));
    }

    /** 人工重试：仅 failed/timed_out；幂等创建新 queued Job，不修改原 Job。 */
    @PostMapping("/{job_id}/retry")
    public ApiResponse<JobRetryData> retry(@PathVariable("job_id") String jobId) {
        return ApiResponse.ok(jobService.retry(currentUserId(), jobId));
    }

    /** 当前登录用户（SaTokenConfig 已对 /api/v1/** 做登录校验）。 */
    private static long currentUserId() {
        return StpUtil.getLoginIdAsLong();
    }
}