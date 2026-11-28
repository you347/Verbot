package com.verbot.harness.dto;

/**
 * 公共取消响应（{@code POST /api/v1/jobs/{job_id}/cancel}）。
 *
 * <p>{@code confirmed=true} 只在 Job 已处于 {@code cancelled} 时返回：queued 取消可立即确认；
 * running 只回 {@code cancel_requested}（confirmed=false），必须等 Python kill 后经内部
 * cancel 确认——不做「假成功」。</p>
 */
public record JobCancelData(String jobId, String state, boolean confirmed) {
}