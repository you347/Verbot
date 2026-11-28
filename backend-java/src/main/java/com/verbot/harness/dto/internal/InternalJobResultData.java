package com.verbot.harness.dto.internal;

import java.time.LocalDateTime;

/**
 * 结果上报响应（{@code InternalJobResultData}）。终态幂等：同状态重复上报返回同一结果，
 * 不重复写事件。
 */
public record InternalJobResultData(
        String jobId,
        String state,
        Integer exitCode,
        LocalDateTime finishedAt) {
}