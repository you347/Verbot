package com.verbot.harness.dto;

import java.util.List;

/**
 * 公共 Job 列表（{@code JobListData}）。
 *
 * <p>{@code cursor} 为不透明键（最后一条 {@code job_id}）；{@code next_cursor} 为空表示已到末页。
 * 排序固定 {@code created_at DESC, job_id DESC}（keyset 分页）；所属任务已软删的 Job 不返回。</p>
 */
public record JobListData(List<JobPublic> jobs, String nextCursor) {
}